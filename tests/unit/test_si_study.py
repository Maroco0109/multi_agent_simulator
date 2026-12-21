import json

import pytest


@pytest.fixture
def study(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import si_study

    return si_study


def test_order_and_legal_fallback(study):
    counts = dict.fromkeys(study.FAILURES, 1)
    prompt = json.dumps({"diagnosis": {"counts": counts}})

    def choose(menu):
        return study.rule_choice(1, prompt, menu, 0)["choice"]

    assert choose(study.PRIORITIES[::-1]) == "reveal_more_tiles"
    assert choose(study.PRIORITIES[1:]) == "escape_before_exhaustion"
    counts["empty"] = 4
    prompt = json.dumps({"diagnosis": {"counts": counts}})
    assert choose(study.PRIORITIES) == "carry_more_before_exit"
    assert choose(("refuel_earlier", "save_supply_for_later")) == "refuel_earlier"


def test_random_choice_reproducible(study):
    menu = study.PRIORITIES
    a = [study.random_choice(1, "", menu, s)["choice"] for s in range(20)]
    assert set(a) == set(menu)
    assert a == [study.random_choice(1, "", menu, s)["choice"] for s in range(20)]


def test_llm_error_consumes_opportunity_and_preserves_usage(study, monkeypatch, tmp_path):
    from si_session import Session, contract

    def fake(genes, cases):
        counts = dict.fromkeys(study.FAILURES, 0)
        return {"": dict(counts, agents=150, score=100, escaped=2, games=1)}, []

    calls = []

    def generate(model, prompt, menu, timeout, limit):
        data = json.loads(prompt)
        assert data["examples"] == [] and "before" not in data
        assert data["instruction"] == study.INSTRUCTION
        calls.append(prompt)
        if len(calls) == 1:
            raise study.ollama.ModelError("TIMEOUT")
        return menu[0], 312, 10

    monkeypatch.setattr(study.ollama, "generate", generate)
    identity = contract(11, "C", "fixture", dict(recall=0, instruction=study.INSTRUCTION))
    session = Session(tmp_path / "session", identity, evaluator=fake)
    assert session.prepare(study.llm_choice)
    session.finish()
    assert session.history[0]["response"] == {"error": "TIMEOUT"}
    assert session.active == study.DEFAULT
    assert session.prepare(study.llm_choice)
    resumed = Session(tmp_path / "session", identity, evaluator=fake, resume=True)
    assert resumed.prepare(study.llm_choice)
    resumed.finish()
    assert len(calls) == 2
    assert resumed.history[1]["usage"]["inputs"] == 312


def test_resume_marks_restored_response_once(study, monkeypatch, tmp_path):
    import si_session

    def measure(genes, cases):
        return {"": dict.fromkeys((*study.FAILURES, "agents"), 0)}, []

    monkeypatch.setattr(study, "measure", measure)
    monkeypatch.setattr(study, "resources", lambda: dict(pressure=1, swap_mib=0))
    monkeypatch.setattr(study.si_maps, "SEEDS", (11,))
    monkeypatch.setattr(si_session, "LIMIT", 2)
    monkeypatch.setitem(study.ARMS, "A", lambda *_: {"error": "TIMEOUT"})
    identity = study.contract(11, "A", "offline", dict(recall=0, policy="SI03-v1"))
    session = si_session.Session(tmp_path / "A-11", identity, evaluator=measure)
    assert session.prepare(study.ARMS["A"])
    study.run(tmp_path, ["A"], resume=True)
    events = (tmp_path / "resources.jsonl").read_text().splitlines()
    assert [json.loads(line)["event"] for line in events] == [
        "start",
        "restored",
        "decision",
        "response",
        "decision",
        "end",
    ]
