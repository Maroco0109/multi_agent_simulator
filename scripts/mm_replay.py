"""MM-05: replay all verified SI decisions using only recorded games and responses."""

import argparse
import json
from collections import Counter
from copy import deepcopy
from pathlib import Path

from mm_recall import retrieve
from mm_registry import verified_sessions
from mm_session import SQLiteSession, history_rows
from si_compare import aggregate, equal
from si_pilot import guard, resources

from mas_sandbox import registry
from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.core.rng import derive_seed
from mas_sandbox.rl import si_maps


def replay(root):
    if root.exists():
        raise ValueError("Replay requires a new output directory")
    initial = resources()
    guard(initial, initial)
    if initial["free_mib"] < 20 * 1024 + 64:
        raise RuntimeError("Insufficient replay disk space")
    _, sources = verified_sessions()
    originals = {
        path.parent / name: registry.sha((path.parent / name).read_bytes())
        for path, _, _ in sources
        for name in ("checkpoint.json", "history.jsonl", "games.jsonl", "summary.csv")
    }
    methods = Counter()
    outcomes = []
    responses = 0
    for path, data, frozen in sources:
        guard(resources(), initial)
        identity = data["identity"]
        tape = dict(current=None, roles=[])

        def evaluate(genes, cases, tape=tape, identity=identity):
            current, roles = tape["current"], tape["roles"]
            if current is None or not roles:
                raise ValueError("Unexpected evaluation")
            role = roles.pop(0)
            expected_genes = current["candidate" if role == "candidate" else "parent"]
            equal(genes, expected_genes)
            expected_cases = si_maps.training(identity["seed"]) if role == "train" else si_maps.GATE
            equal(cases, expected_cases)
            games = deepcopy(current["games"][role])
            return aggregate(games, cases), games

        run = SQLiteSession(root, "replay", identity, evaluator=evaluate)
        for event in data["history"]:
            tape["current"] = event
            roles = ["train"] + (["parent", "candidate"] if event["candidate"] else [])
            tape["roles"] = roles
            calls = []

            def recorded(step, prompt, menu, rng, event=event, identity=identity, calls=calls):
                equal(step, event["step"])
                equal(prompt, event["prompt"])
                equal(sorted(menu), sorted(json.loads(event["prompt"])["menu"]))
                equal(rng, derive_seed(identity["seed"], "si", step))
                calls.append(step)
                response = deepcopy(event["response"])
                return (response, deepcopy(event["usage"])) if "usage" in event else response

            if not run.prepare(recorded):
                raise ValueError("Replay terminated before the recorded history")
            equal(calls, [event["step"]])
            equal(run.pending["recall"], event["recall"])
            run.finish()
            equal(roles, [])
            equal(run.history[-1], {k: v for k, v in event.items() if k != "games"})
            methods[event.get("method", identity["settings"].get("retrieval", "none"))] += 1
            responses += 1
        equal(run.state(), data["state"])
        equal(run.state()["active"], frozen["genes"])
        with registry.connect(root) as db:
            stored = history_rows(db, run.sid, games=True)
            equal(stored, data["history"])
        restored = SQLiteSession(root, "replay", identity, resume=True, evaluator=evaluate)
        equal(restored.state(), data["state"])
        outcomes.append(
            dict(
                session=path.parent.name,
                steps=len(stored),
                version=run.state()["version"],
                genes=run.state()["active"],
                history_sha256=sha256_hex(canonical_json(stored)),
            )
        )
    with registry.connect(root) as db:
        # Recheck with all other arms, seeds and future decisions already present.
        historical = 0
        for _, data, _ in sources:
            identity = data["identity"]
            settings = identity["settings"]
            sid = f"replay/{identity['arm']}-{identity['seed']}"
            for event in data["history"]:
                method, examples = retrieve(
                    db,
                    sid,
                    identity,
                    event["step"],
                    event["diagnosis"],
                    settings["recall"],
                    settings.get("retrieval", "recent"),
                )
                if "method" in event:
                    equal(method, event["method"])
                equal(examples, json.loads(event["prompt"])["examples"])
                equal([e["step"] for e in examples], event["recall"])
                historical += 1
        counts = {
            table: db.execute(f"SELECT count(*) FROM {table}").fetchone()[0]
            for table in ("sessions", "steps", "games", "recalls", "requests")
        }
        equal(
            [counts[k] for k in ("sessions", "steps", "games", "recalls", "requests")],
            [18, 180, 19800, 216, 180],
        )
        equal(db.execute("SELECT count(*) FROM requests WHERE phase!='done'").fetchone()[0], 0)
        equal([tuple(row) for row in db.execute("PRAGMA foreign_key_check")], [])
        equal([row[0] for row in db.execute("PRAGMA integrity_check")], ["ok"])
        audit = registry.audit(db, root)
        if any(audit.values()):
            raise ValueError(f"Artifact audit failed: {audit}")
    if any(registry.sha(path.read_bytes()) != digest for path, digest in originals.items()):
        raise ValueError("Replay modified source files")
    result = dict(
        counts,
        recorded_responses=responses,
        historical_queries=historical,
        model_calls=0,
        new_games=0,
        methods=dict(methods),
        exact_match=True,
        sources_unchanged=True,
        foreign_keys="ok",
        integrity="ok",
        outcomes=outcomes,
    )
    output = root / "exports"
    output.mkdir()
    (output / "replay.json").write_text(json.dumps(result, indent=2) + "\n")
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(json.dumps(replay(parser.parse_args().root), indent=2))
