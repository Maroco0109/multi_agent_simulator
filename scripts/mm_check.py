"""MM-03: independently compare every migrated row with the original JSONL exports."""

import argparse
import json
from collections import defaultdict
from pathlib import Path

from mas_sandbox import registry
from mas_sandbox.core.canonical import canonical_json


def equal(actual, expected, label):
    if canonical_json(actual) != canonical_json(expected):
        raise ValueError(f"Migration mismatch in {label}")


def read_rows(path):
    return [json.loads(line) for line in path.read_text().splitlines()]


def check(root):
    counts = dict(sessions=0, steps=0, games=0, recalls=0)
    with registry.connect(root) as db:
        db.execute("PRAGMA query_only=ON")
        sessions = list(db.execute("SELECT id,arm,seed,run_id FROM sessions ORDER BY arm,seed"))
        expected_pairs = [(arm, seed) for arm in "ABCDEF" for seed in (11, 22, 33)]
        equal([(r["arm"], r["seed"]) for r in sessions], expected_pairs, "session set")
        for session in sessions:
            arm, seed, session_id = session["arm"], session["seed"], session["id"]
            stage = "03" if arm in "ABC" else "04" if arm in "DE" else "05"
            equal(session["run_id"], f"si-{stage}", f"{session_id} source")
            folder = Path(f"runs/si-{stage}/{arm}-{seed}")
            expected_history = read_rows(folder / "history.jsonl")
            stored_steps = list(
                db.execute("SELECT * FROM steps WHERE session_id=? ORDER BY step", (session_id,))
            )
            equal(
                [r["step"] for r in stored_steps],
                [r["step"] for r in expected_history],
                f"{session_id} step keys",
            )
            for step, event in zip(stored_steps, expected_history, strict=True):
                label = f"{session_id} step {step['step']}"
                for key in ("version_before", "version", "decision"):
                    equal(step[key], event[key], label)
                for key in ("parent", "candidate", "active"):
                    equal(json.loads(step[key] or "null"), event[key], label)
                diagnosis = event["diagnosis"]
                equal(step["agents"], diagnosis["agents"], label)
                equal(step["primary_failure"], diagnosis["primary"], label)
                for key, count in diagnosis["counts"].items():
                    equal(step[key], count, label)
                for key in ("inputs", "outputs", "elapsed_ms"):
                    equal(step[key], event.get("usage", {}).get(key), label)
                method = event.get("method", {"D": "recent", "E": "similar"}.get(arm, "none"))
                equal(step["method"], method, label)
                equal(step["reward_total"], event.get("reward_total", 0), label)
            details = list(
                db.execute(
                    "SELECT step,payload FROM step_details WHERE session_id=? ORDER BY step",
                    (session_id,),
                )
            )
            history = []
            for detail in details:
                recalls = list(
                    db.execute(
                        "SELECT position,prior_step FROM recalls "
                        "WHERE session_id=? AND step=? ORDER BY position",
                        (session_id, detail["step"]),
                    )
                )
                equal(
                    [r["position"] for r in recalls],
                    list(range(len(recalls))),
                    f"{session_id} recall positions",
                )
                row = json.loads(detail["payload"])
                equal(row["step"], detail["step"], f"{session_id} detail key")
                row["recall"] = [r["prior_step"] for r in recalls]
                history.append(row)
                counts["recalls"] += len(recalls)
            equal(history, expected_history, f"{session_id} complete history")
            expected_games = defaultdict(list)
            for game in read_rows(folder / "games.jsonl"):
                role, step = game.pop("role"), game.pop("step")
                expected_games[(step, role)].append(game)
            actual_games = defaultdict(list)
            for game in db.execute(
                "SELECT step,role,position,suffix,seed,payload FROM games "
                "WHERE session_id=? ORDER BY step,role,position",
                (session_id,),
            ):
                key = (game["step"], game["role"])
                equal(game["position"], len(actual_games[key]), f"{session_id} game positions")
                payload = json.loads(game["payload"])
                for field in ("seed", "suffix"):
                    equal(game[field], payload[field], f"{session_id} game {field}")
                actual_games[key].append(payload)
                counts["games"] += 1
            equal(sorted(actual_games), sorted(expected_games), f"{session_id} game groups")
            for key in expected_games:
                equal(actual_games[key], expected_games[key], f"{session_id} games {key}")
            counts["sessions"] += 1
            counts["steps"] += len(history)
        for table in counts:
            equal(
                db.execute(f"SELECT count(*) FROM {table}").fetchone()[0],
                counts[table],
                f"{table} global count",
            )
        equal([tuple(r) for r in db.execute("PRAGMA foreign_key_check")], [], "foreign keys")
        equal([r[0] for r in db.execute("PRAGMA integrity_check")], ["ok"], "integrity")
    equal([counts[k] for k in ("sessions", "steps", "games")], [18, 180, 19800], "published counts")
    return dict(counts, exact_match=True, foreign_keys="ok", integrity="ok")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    print(json.dumps(check(parser.parse_args().root), indent=2))
