"""MM-07: load trusted restored models and verify the published replay history."""

import argparse
import json
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import TemporaryDirectory

from mm_backup import digest as file_digest
from mm_models import inspect
from mm_session import SQLiteSession, history_rows
from si_compare import equal

from mas_sandbox import registry
from mas_sandbox.core.canonical import canonical_json, sha256_hex

DOCS = Path("docs/experiments")


def trusted_models():
    tiny = json.loads((DOCS / "19-tiny-manifest.json").read_text())["checkpoints"]
    for name, digest in tiny.items():
        yield "q", f"q:{name}", Path(f"q/{name}.json"), digest
    race = json.loads((DOCS / "19-race-manifest.json").read_text())["checkpoints"]
    for source, digest in race.items():
        path = Path(source)
        name = (
            path.stem
            if path.parent.name == "100k"
            else f"{path.parent.name}-{path.stem.split('-')[0]}"
        )
        yield "ppo", f"ppo:{name}", Path(path.parent.name) / path.name, digest


def check(root):
    database = root / "registry.sqlite3"
    before = file_digest(database)
    counts = Counter()
    with closing(sqlite3.connect(database.resolve().as_uri() + "?mode=ro", uri=True)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        equal(db.execute("PRAGMA user_version").fetchone()[0], 3)
        equal([tuple(row) for row in db.execute("PRAGMA foreign_key_check")], [])
        equal([row[0] for row in db.execute("PRAGMA integrity_check")], ["ok"])
        if any(registry.audit(db, root).values()):
            raise ValueError("Artifact audit failed")
        with TemporaryDirectory(prefix="mm-restore-load-") as temporary:
            for kind, model, relative, digest in trusted_models():
                if relative.is_absolute() or ".." in relative.parts:
                    raise ValueError("Invalid published model path")
                path = registry.resolve(db, root, model, 1)
                payload = path.read_bytes()
                equal(registry.sha(payload), digest)
                copy = Path(temporary) / relative
                copy.parent.mkdir(parents=True, exist_ok=True)
                copy.write_bytes(payload)
                result = inspect(copy, kind, digest)
                if result["status"] != "verified":
                    raise ValueError(f"Restored model failed to load: {model} {result['status']}")
                counts[kind] += 1
        equal(dict(counts), {"q": 40, "ppo": 15})
        equal(registry.active(db, "si:F-11"), 3)
        registry.resolve(db, root, "si:F-11", 3)
        legacy = list(
            db.execute("SELECT model,version,capability FROM versions WHERE kind='legacy_q'")
        )
        equal(len(legacy), 3)
        for row in legacy:
            equal(row["capability"], "unsupported")
            try:
                registry.resolve(db, root, row["model"], row["version"])
            except ValueError:
                continue
            raise ValueError("Legacy Q unexpectedly became loadable")
        published = json.loads((DOCS / "31-mm-replay.json").read_text())
        equal(db.execute("SELECT count(*) FROM sessions").fetchone()[0], 18)
        for outcome in published["outcomes"]:
            sid = f"replay/{outcome['session']}"
            history = history_rows(db, sid, games=True)
            equal(sha256_hex(canonical_json(history)), outcome["history_sha256"])
            equal(len(history), outcome["steps"])
        for table in ("steps", "games", "recalls", "requests"):
            equal(db.execute(f"SELECT count(*) FROM {table}").fetchone()[0], published[table])
        row = db.execute("SELECT identity FROM sessions WHERE id='replay/F-11'").fetchone()
        if row is None:
            raise ValueError("Missing F-11 session")
        identity = json.loads(row[0])
        score_event = json.loads(
            db.execute(
                "SELECT payload FROM step_details WHERE session_id='replay/F-11' AND step=9"
            ).fetchone()[0]
        )
        score = sum(group["score"] for group in score_event["after"].values())
        equal(score, 4520)
    restored = SQLiteSession(root, "replay", identity, resume=True)
    equal(restored.state()["version"], 3)
    equal(restored.state()["active"], [35, 3, 30, 0, 0])
    equal(restored.state()["step"], 11)
    if restored.pending is not None or restored.can_prepare():
        raise ValueError("Completed F-11 resumed as unfinished")
    equal(file_digest(database), before)
    return dict(
        q_loaded=40,
        ppo_loaded=15,
        legacy_quarantined=3,
        sessions=18,
        steps=180,
        games=19800,
        recalls=216,
        f11_version=3,
        f11_gate_score=score,
        database_unchanged=True,
        integrity="ok",
        foreign_keys="ok",
        model_calls=0,
    )


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(json.dumps(check(parser.parse_args().root), indent=2))
