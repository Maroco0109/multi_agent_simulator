"""Kill actual processes at each durable MM-04 boundary and recover the same round."""

import os
import subprocess
import sys
from pathlib import Path

import pytest

PROGRAM = r"""
import json
import os
import sys
from pathlib import Path

from mm_session import SQLiteSession
from si_session import FAILURES, contract
from mas_sandbox import registry

root, phase, boundary = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
identity = contract(11, "F", "fixture", {"recall": 3, "retrieval": "adaptive"})

def evaluate(genes, cases):
    row = dict.fromkeys(FAILURES, 0)
    row.update(games=1, agents=3, unseen=1, empty=1,
               score=genes[0], escaped=2)
    game = dict(row, suffix=cases[0][0], seed=cases[0][1])
    return {"": row}, [game]

def respond(*args):
    with (root / "calls.txt").open("a") as output:
        output.write("call\n")
    return {"choice": "refuel_earlier"}

run = SQLiteSession(root, "crash", identity,
                    resume=phase != "crash", evaluator=evaluate)
if phase == "crash":
    assert run.prepare(respond)
    run.finish()
    assert run.state()["version"] == 1
    def die(stage):
        if stage == boundary:
            os._exit(77)
    run.boundary = die
    assert run.prepare(respond)
    run.finish()
    raise AssertionError("Expected boundary did not terminate process")

if len(run.history) == 1:
    assert run.prepare(respond)
    run.finish()
assert len(run.history) == 2
expected_calls = 1 if boundary == "request" else 2
assert len((root / "calls.txt").read_text().splitlines()) == expected_calls
second = run.history[-1]
assert second["decision"] == ("error" if boundary == "request" else "accept")
reward = 0 if boundary == "request" else 5
assert second["reward_total"] == reward
assert run.state()["version"] == (1 if boundary == "request" else 2)
assert run.state()["step"] == 3
assert run.pending is None
with registry.connect(root) as db:
    assert db.execute("SELECT count(*) FROM steps").fetchone()[0] == 2
    assert db.execute("SELECT sum(reward_total) FROM method_stats").fetchone()[0] == reward
    assert db.execute("SELECT count(*) FROM versions WHERE model=?",
                      ("live:crash/F-11",)).fetchone()[0] == run.state()["version"] + 1
    assert not db.execute("PRAGMA foreign_key_check").fetchall()
    assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
"""


@pytest.mark.parametrize("boundary", ["request", "response", "before_commit", "after_commit"])
def test_process_death_does_not_repeat_call_or_promotion(tmp_path, boundary):
    repository = Path(__file__).resolve().parents[2]
    environment = dict(os.environ, PYTHONPATH=f"{repository / 'src'}:{repository / 'scripts'}")

    def execute(phase):
        return subprocess.run(
            [sys.executable, "-c", PROGRAM, str(tmp_path), phase, boundary],
            cwd=repository,
            env=environment,
            capture_output=True,
            text=True,
            timeout=30,
        )

    result = execute("crash")
    assert result.returncode == 77, result.stdout + result.stderr
    for _ in range(2):
        result = execute("recover")
        assert result.returncode == 0, result.stdout + result.stderr
