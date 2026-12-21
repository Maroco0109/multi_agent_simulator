import json

import pytest


@pytest.fixture
def session_module(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import si_session

    return si_session


def experience(module, step, unseen, lost=0):
    counts = dict.fromkeys(module.FAILURES, 0)
    counts.update(unseen=unseen, lost_agents=lost)
    return dict(
        step=step,
        diagnosis=dict(counts=counts, agents=150, primary="unseen"),
        candidate=[30, 3, 25, 0, 0],
        decision="fewer_escapes",
        response={"choice": "escape_before_exhaustion"},
        after={"private_gate_score": 42},
    )


def test_recent_and_similar_select_cases_with_latest_tie_break(session_module):
    m = session_module
    history = [
        experience(m, 1, 10),
        experience(m, 2, 9),
        experience(m, 3, 10, 8),
        experience(m, 4, 11),
        experience(m, 5, 9),
    ]
    diagnosis = experience(m, 6, 10)["diagnosis"]
    recent = m.recall_examples(history, diagnosis, 3, "recent")
    similar = m.recall_examples(history, diagnosis, 3, "similar")
    assert [h["step"] for h in recent] == [3, 4, 5]
    assert [h["step"] for h in similar] == [1, 4, 5]
    assert all(set(h) == {"step", "decision", "diagnosis", "response"} for h in similar)
    assert history[0]["after"] == {"private_gate_score": 42}


@pytest.mark.parametrize("method", ["recent", "similar"])
def test_empty_zero_and_error_examples(session_module, method):
    m = session_module
    h = experience(m, 1, 5)
    diagnosis = h["diagnosis"]
    assert m.recall_examples([], diagnosis, 3, method) == []
    assert m.recall_examples([h], diagnosis, 0, method) == []
    h.update(candidate=None, response={"error": "TIMEOUT"}, decision="error")
    result = m.recall_examples([h], diagnosis, 3, method)
    assert result[0]["response"] is None and result[0]["decision"] == "error"


@pytest.mark.parametrize("method", ["recent", "similar"])
def test_resume_keeps_completed_history_and_isolates_sessions(session_module, tmp_path, method):
    m = session_module

    def measure(genes, cases):
        assert cases == m.si_maps.training(11)
        counts = dict.fromkeys(m.FAILURES, 0)
        return {"": dict(counts, agents=150, games=50)}, []

    identity = m.contract(
        11, "D" if method == "recent" else "E", "fixture", dict(recall=3, retrieval=method)
    )
    run = m.Session(tmp_path / "first", identity, evaluator=measure)
    prompts = []

    def respond(step, prompt, menu, seed):
        prompts.append(json.loads(prompt))
        return {"error": "TIMEOUT"}

    assert run.prepare(respond)
    assert prompts[-1]["examples"] == []
    run.finish()
    assert run.prepare(respond)
    assert [h["step"] for h in prompts[-1]["examples"]] == [1]
    resumed = m.Session(tmp_path / "first", identity, resume=True, evaluator=measure)
    assert resumed.prepare(respond) and len(prompts) == 2
    resumed.finish()
    assert resumed.prepare(respond)
    assert [h["step"] for h in prompts[-1]["examples"]] == [1, 2]
    assert "before" not in prompts[-1] and "after" not in prompts[-1]
    fresh = m.Session(tmp_path / "other", identity, evaluator=measure)
    assert fresh.prepare(respond)
    assert prompts[-1]["examples"] == []
    changed = m.contract(11, identity["arm"], "fixture", dict(recall=0, retrieval=method))
    with pytest.raises(ValueError, match="mismatch"):
        m.Session(tmp_path / "first", changed, resume=True, evaluator=measure)
