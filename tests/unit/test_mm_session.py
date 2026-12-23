import json
import sqlite3

import pytest

from mas_sandbox import registry


@pytest.fixture
def session(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import mm_session
    import si_session

    def evaluate(genes, cases):
        with registry.connect(tmp_path) as db:
            db.execute("BEGIN IMMEDIATE")
            db.rollback()
        row = dict.fromkeys(si_session.FAILURES, 0)
        row.update(games=1, agents=3, score=genes[0], escaped=3)
        return {"": row}, [dict(row, suffix="", seed=cases[0][1])]

    identity = si_session.contract(11, "F", "fixture", dict(recall=3, retrieval="adaptive"))

    def start(resume=True, **changes):
        return mm_session.SQLiteSession(
            tmp_path, "study", dict(identity, **changes), resume=resume, evaluator=evaluate
        )

    return start


def unexpected(*args):
    pytest.fail("Proposal was called again")


def test_recorded_response_after_interrupted_call(session, tmp_path):
    run = session(False)

    def interrupt(*args):
        with registry.connect(tmp_path) as db:
            db.execute("BEGIN IMMEDIATE")
            assert db.execute("SELECT phase FROM requests").fetchone()[0] == "request"
        raise TimeoutError

    with pytest.raises(TimeoutError):
        run.prepare(interrupt)
    run = session()
    assert run.prepare(unexpected, recorded=({"choice": "refuel_earlier"}, {"inputs": 10}))
    resumed = session()
    assert resumed.prepare(unexpected)
    resumed.finish()
    with pytest.raises(ValueError, match="Stale"):
        run.finish()
    assert run.history == []
    assert not list(tmp_path.rglob("*.json*"))
    session().export(tmp_path / "result")
    event = json.loads((tmp_path / "result/history.jsonl").read_text())
    assert event["decision"] == "accept"
    assert event["usage"] == {"inputs": 10}
    assert len((tmp_path / "result/games.jsonl").read_text().splitlines()) == 3


@pytest.mark.parametrize("recovery", ["fresh", "recorded", "unknown_then_recorded"])
def test_failed_response_write_retries_known_answer(session, tmp_path, recovery):
    run = session(False)
    answer = ({"choice": "refuel_earlier"}, {"inputs": 10})

    if recovery != "fresh":

        def interrupt(*args):
            raise TimeoutError

        with pytest.raises(TimeoutError):
            run.prepare(interrupt)
        run = session()

    with registry.connect(tmp_path) as db:
        db.execute(
            """CREATE TRIGGER fail_response BEFORE UPDATE ON requests
            WHEN NEW.phase='response' BEGIN
                SELECT RAISE(ABORT, 'simulated response write failure');
            END"""
        )

    with pytest.raises(sqlite3.IntegrityError, match="response write failure"):
        if recovery == "fresh":
            run.prepare(lambda *_: answer)
        else:
            run.prepare(unexpected, recorded=answer if recovery == "recorded" else None)

    assert run.pending is None
    with registry.connect(tmp_path) as db:
        assert db.execute("SELECT phase FROM requests").fetchone()[0] == "request"
        db.execute("DROP TRIGGER fail_response")

    assert run.prepare(unexpected, recorded=answer if recovery == "unknown_then_recorded" else None)
    assert run.pending["response"] == answer[0]
    assert run.pending["usage"] == answer[1]
    assert run.pending["candidate"] is not None
    restored = session()
    assert restored.prepare(unexpected)
    assert restored.pending["response"] == answer[0]
    restored.finish()
    with pytest.raises(ValueError, match="Stale"):
        run.finish()
    assert len(session().history) == 1


def test_resume_checks_identity_and_response(session, tmp_path):
    run = session(False)
    run.prepare(lambda *_: {"choice": "refuel_earlier"})
    for key, value in [
        ("settings", {}),
        ("panel", "different"),
        ("seed", 22),
        ("arm", "A"),
        ("model_id", "other"),
        ("drop", 999),
    ]:
        with pytest.raises(ValueError, match="mismatch"):
            session(**{key: value})
    with registry.connect(tmp_path) as db:
        db.execute("UPDATE requests SET payload='{}'")
    with pytest.raises(ValueError, match="integrity"):
        session()


def test_three_unknown_responses_end_session(session, tmp_path):
    run = session(False)

    def stop(*args):
        raise TimeoutError

    for _ in range(3):
        with pytest.raises(TimeoutError):
            run.prepare(stop)
        run = session()
        assert run.prepare(unexpected)
        run.finish()
    assert not session().prepare(unexpected)
    with registry.connect(tmp_path) as db:
        assert tuple(db.execute("SELECT status,next_step,version FROM sessions").fetchone()) == (
            "complete",
            4,
            0,
        )
        assert db.execute("SELECT count(*) FROM requests WHERE phase='done'").fetchone()[0] == 3


def finish_valid(run, rounds=6):
    def respond(step, prompt, menu, rng):
        return {"choice": menu[0]}

    for _ in range(rounds):
        assert run.prepare(respond)
        assert run.pending["candidate"] is not None
        run.finish()


def test_history_access_and_checkpoint_compatibility(session):
    from mas_sandbox.core.canonical import canonical_json, sha256_hex

    run = session(False)
    finish_valid(run)
    history = list(run.history)
    expected = sha256_hex(canonical_json([run.identity, history, run.state()]))
    assert run.checkpoint() == expected
    restored = session()
    assert restored.checkpoint() == expected
    assert canonical_json(list(restored.history)) == canonical_json(history)
    for index in (0, 2, -1, -4):
        assert canonical_json(restored.history[index]) == canonical_json(history[index])
    for window in (slice(1, 4), slice(-3, None), slice(None, None, -1), slice(0, 0)):
        assert canonical_json(restored.history[window]) == canonical_json(history[window])
    with pytest.raises(IndexError):
        _ = restored.history[6]


@pytest.mark.parametrize("target", ["payload", "recall"])
def test_old_history_tamper_blocks_resume(session, tmp_path, target):
    run = session(False)
    finish_valid(run)
    with registry.connect(tmp_path) as db:
        if target == "payload":
            raw = db.execute("SELECT payload FROM step_details WHERE step=1").fetchone()[0]
            data = json.loads(raw)
            data["response"] = {"choice": "changed"}
            db.execute("UPDATE step_details SET payload=? WHERE step=1", (json.dumps(data),))
        else:
            assert db.execute("SELECT count(*) FROM recalls WHERE step=3").fetchone()[0] > 0
            db.execute("DELETE FROM recalls WHERE step=3")
    with pytest.raises(ValueError, match="mismatch"):
        session()


def test_failed_commit_can_retry_same_object(session, tmp_path):
    from mas_sandbox.core.canonical import canonical_json

    run = session(False)
    finish_valid(run, 5)
    before = canonical_json([list(run.history), run.state()])
    digest = run.checkpoint()
    assert run.prepare(lambda step, prompt, menu, rng: {"choice": menu[0]})
    pending = canonical_json(run.pending)

    def fail(stage):
        if stage == "before_commit":
            raise OSError("simulated commit failure")

    run.boundary = fail
    with pytest.raises(OSError, match="commit failure"):
        run.finish()
    assert canonical_json([list(run.history), run.state()]) == before
    assert run.checkpoint() == digest
    assert canonical_json(run.pending) == pending
    with registry.connect(tmp_path) as db:
        assert db.execute("SELECT count(*) FROM steps").fetchone()[0] == 5
        assert db.execute("SELECT phase FROM requests WHERE step=6").fetchone()[0] == "response"
    run.boundary = lambda stage: None
    assert run.prepare(unexpected)
    run.finish()
    restored = session()
    assert len(restored.history) == 6
    assert restored.checkpoint() == run.checkpoint()
    assert restored.pending is None


def test_restore_streams_history_and_uses_two_ordered_queries(session, monkeypatch):
    from contextlib import contextmanager

    run = session(False)
    finish_valid(run, 8)
    statements = []
    connect = registry.connect

    @contextmanager
    def traced(*args, **kwargs):
        with connect(*args, **kwargs) as db:
            db.set_trace_callback(statements.append)
            yield db

    monkeypatch.setattr(registry, "connect", traced)
    restored = session()
    assert len(restored.history) == 8
    assert [e["step"] for e in restored.history.tail] == [6, 7, 8]
    assert restored.state() == run.state()
    assert restored.checkpoint() == run.checkpoint()
    for name in ("steps", "recalls"):
        assert sum(f"FROM {name} " in " ".join(s.split()) for s in statements) == 1
    assert not any("FROM games" in s for s in statements)
    assert [h["step"] for h in restored.history[5:0:-2]] == [6, 4, 2]


@pytest.mark.parametrize(
    "change",
    [
        "reward_total=100000",
        "method='wrong'",
        "decision='error'",
        "empty=empty+1",
        "primary_failure='wrong'",
        "agents=agents+1",
        "candidate=NULL",
    ],
)
def test_recovery_rejects_inconsistent_search_data(session, tmp_path, change):
    run = session(False)
    finish_valid(run, 5)
    with registry.connect(tmp_path) as db:
        assert db.execute(f"UPDATE steps SET {change} WHERE step=1").rowcount == 1
        assert db.execute("PRAGMA integrity_check").fetchone()[0] == "ok"
    with pytest.raises(ValueError, match="Search projection mismatch"):
        session()
