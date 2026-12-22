"""MM-03: import verified, completed SI sessions into an MM-02 registry."""

import argparse
import json
import shutil
import sqlite3
from collections import Counter
from contextlib import closing
from pathlib import Path
from tempfile import NamedTemporaryFile

from mm_registry import verified_sessions
from si_pilot import guard, resources
from si_session import FAILURES

from mas_sandbox import registry
from mas_sandbox.core.canonical import canonical_json, sha256_hex


def upgrade(db, root):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version in (2, 3):
        return
    if version != 1 or db.in_transaction:
        raise ValueError("Expected an idle v1 registry")
    backup_registry(db, root, "mm03")
    db.executescript(Path(__file__).with_name("mm_memory.sql").read_text())


def backup_registry(db, root, stage):
    with NamedTemporaryFile(
        dir=root, prefix=f"before-{stage}-", suffix=".sqlite3", delete=False
    ) as f:
        with closing(sqlite3.connect(f.name)) as backup:
            db.backup(backup)
            if backup.execute("PRAGMA integrity_check").fetchall() != [("ok",)]:
                raise ValueError("Registry backup failed integrity check")


def search_fields(event, default_method):
    """Columns used for ranking and adaptive search, in steps schema order."""
    diagnosis = event["diagnosis"]
    return (
        diagnosis["agents"],
        *(diagnosis["counts"][key] for key in FAILURES),
        diagnosis["primary"] or "",
        event.get("method", default_method),
        event["decision"],
        event.get("reward_total", 0),
    )


def project(run_id, data, digest, *, model=None):
    identity, state = data["identity"], data["state"]
    arm, seed = identity["arm"], identity["seed"]
    model = model or f"si:{arm}-{seed}"
    sid = f"{run_id}/{arm}-{seed}"
    settings = identity["settings"]
    session = (
        sid,
        run_id,
        arm,
        seed,
        model,
        state["version"],
        canonical_json(identity),
        sha256_hex(canonical_json(settings)),
        identity["panel"],
        digest,
        canonical_json(state["active"]),
        state["step"],
        identity["limit"],
        str(state["rng_seed"]),
        "complete",
    )
    rows = dict(sessions=[session], steps=[], step_details=[], recalls=[], games=[])
    uses, rewards = Counter(), Counter()
    for event in data["history"]:
        step = event["step"]
        search = search_fields(event, settings.get("retrieval", "none"))
        method, _, reward = search[-3:]
        if method != "none":
            uses[method] += 1
            rewards[method] += reward
        usage = event.get("usage", {})
        rows["steps"].append(
            (
                sid,
                step,
                model,
                event["version_before"],
                event["version"],
                canonical_json(event["parent"]),
                canonical_json(event["candidate"]) if event["candidate"] is not None else None,
                canonical_json(event["active"]),
                *search,
                usage.get("inputs"),
                usage.get("outputs"),
                usage.get("elapsed_ms"),
            )
        )
        detail = {k: v for k, v in event.items() if k not in ("games", "recall")}
        rows["step_details"].append((sid, step, canonical_json(detail)))
        rows["recalls"].extend((sid, step, i, prior) for i, prior in enumerate(event["recall"]))
        for role, games in event["games"].items():
            rows["games"].extend(
                (sid, step, role, i, g["suffix"], g["seed"], canonical_json(g))
                for i, g in enumerate(games)
            )
    rows["method_stats"] = [(sid, m, count, rewards[m]) for m, count in uses.items()]
    rows["seen"] = [(sid, canonical_json(g)) for g in state["seen"]]
    return rows


def insert_rows(db, table, rows):
    if rows:
        marks = ",".join("?" for _ in rows[0])
        db.executemany(f"INSERT INTO {table} VALUES ({marks})", rows)


def import_session(db, rows):
    """Commit one session or roll it back. Never silently skip a conflicting retry."""
    sid = rows["sessions"][0][0]
    with db:
        db.execute("BEGIN IMMEDIATE")
        existing = db.execute("SELECT 1 FROM sessions WHERE id=?", (sid,)).fetchone()
        for table, expected in rows.items():
            if not existing:
                insert_rows(db, table, expected)
            key = "id" if table == "sessions" else "session_id"
            stored = db.execute(f"SELECT * FROM {table} WHERE {key}=?", (sid,))
            if sorted(map(tuple, stored)) != sorted(expected):
                raise ValueError(f"Migration conflict: {sid} {table}")


def migrate(root):
    initial = resources()
    guard(initial, initial)
    used = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    reserve = (root / "registry.sqlite3").stat().st_size + 64 * 2**20
    if used + reserve > 2**31 or shutil.disk_usage(root).free - reserve < 20 * 2**30:
        raise RuntimeError("Disk budget exceeded")
    _, sources = verified_sessions()
    with registry.connect(root) as db:
        for path, data, row in sources:
            model = f"si:{path.parent.name}"
            for version in range(data["state"]["version"] + 1):
                registry.resolve(db, root, model, version)
                meta = db.execute(
                    "SELECT metadata FROM versions WHERE model=? AND version=?", (model, version)
                ).fetchone()[0]
                if json.loads(meta)["checkpoint"] != row["checkpoint"]:
                    raise ValueError(f"Registry source mismatch: {model}")
        guard(resources(), initial)
        upgrade(db, root)
        before = db.total_changes
        totals = Counter()
        for path, data, row in sources:
            rows = project(path.parent.parent.name, data, row["checkpoint"])
            import_session(db, rows)
            totals.update({k: len(v) for k, v in rows.items()})
        if db.execute("PRAGMA foreign_key_check").fetchone():
            raise ValueError("Broken foreign key")
        return dict(added=db.total_changes - before, verified=totals)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(json.dumps(migrate(parser.parse_args().root), indent=2))
