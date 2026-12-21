import json

import pytest


@pytest.fixture
def si(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import si_session

    return si_session


def test_schedule_balances_exploration_and_mean_reward(si):
    history = []
    expected = ["none", "recent", "similar", "counterexample", "recent", "similar"]
    rewards = [300, 30, 90, 0, 0, 0]
    for method, reward in zip(expected, rewards, strict=True):
        assert si.adaptive_method(history) == method
        history.append(dict(method=method, reward_total=reward))
    assert si.adaptive_method(history) == "counterexample"
    history.append(dict(method="counterexample", reward_total=0))
    assert si.adaptive_method(history) == "similar"
    # Two 30-point rewards have a lower mean than one 45-point reward.
    history = [
        dict(method=m, reward_total=r)
        for m, r in zip(
            ["none", "recent", "similar", "counterexample", "recent"],
            [300, 30, 45, 0, 30],
            strict=True,
        )
    ]
    assert si.adaptive_method(history) == "similar"


def test_counterexamples_prefer_rejections_and_fill_without_duplicates(si):
    def case(step, count, decision="fewer_escapes", primary="unseen"):
        counts = dict.fromkeys(si.FAILURES, 0)
        counts["unseen"] = count
        return dict(
            step=step,
            diagnosis=dict(primary=primary, counts=counts, agents=150),
            decision=decision,
            candidate=None if decision == "error" else [35, 3, 20, 0, 0],
            response={"choice": "refuel_earlier"},
        )

    history = [
        case(1, 50),
        case(2, 0, "accept"),
        case(3, 0, primary="empty"),
        case(4, 0, "error"),
        case(5, 50),
    ]
    diagnosis = case(6, 0)["diagnosis"]
    chosen = si.recall_examples(history, diagnosis, 2, "counterexample")
    assert [h["step"] for h in chosen] == [1, 5]
    chosen = si.recall_examples(history, diagnosis, 3, "counterexample")
    assert [h["step"] for h in chosen] == [1, 4, 5]
    diagnosis["primary"] = None
    assert si.recall_examples(history, diagnosis, 3, "counterexample") == si.recall_examples(
        history, diagnosis, 3, "similar"
    )


def test_adaptive_reward_resume_and_session_isolation(si, tmp_path):
    def measure(genes, cases):
        row = dict.fromkeys(si.FAILURES, 0)
        row.update(agents=150, games=30, score=genes[0] * 30, escaped=90)
        return {"": row}, []

    identity = si.contract(11, "F", "fixture", dict(recall=3, retrieval="adaptive"))
    run = si.Session(tmp_path / "first", identity, evaluator=measure)
    prompts = []

    def respond(step, prompt, menu, seed):
        prompts.append(json.loads(prompt))
        return {"choice": "refuel_earlier"} if step <= 2 else {"error": "TIMEOUT"}

    assert run.prepare(respond)
    assert run.pending["method"] == "none"
    assert prompts[-1]["examples"] == []
    run.finish()
    assert run.history[-1]["reward_total"] == 0
    assert run.prepare(respond)
    assert run.pending["method"] == "recent"
    resumed = si.Session(tmp_path / "first", identity, evaluator=measure, resume=True)
    assert resumed.prepare(respond) and len(prompts) == 2
    resumed.finish()
    assert resumed.history[-1]["reward_total"] == 150
    assert resumed.prepare(respond)
    assert resumed.pending["method"] == "similar"
    resumed.finish()
    assert resumed.history[-1]["reward_total"] == 0
    fresh = si.Session(tmp_path / "other", identity, evaluator=measure)
    assert fresh.prepare(respond)
    assert fresh.pending["method"] == "none"
    assert prompts[-1]["examples"] == []
