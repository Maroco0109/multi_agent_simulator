import json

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
