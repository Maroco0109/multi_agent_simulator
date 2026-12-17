import json
from concurrent.futures import ThreadPoolExecutor

import pytest

from mas_sandbox.rl import improvement as imp


@pytest.mark.parametrize(
    ("score", "escaped", "expected"),
    [(101, 2, "accept"), (101, 1, "regression"), (100, 3, "tie"), (90, 3, "regression")],
)
def test_gate(score, escaped, expected):
    assert imp.verdict(imp.Result(100, 2, 1, 1, 1), imp.Result(score, escaped, 1, 1, 1)) == expected


def test_separate_maps_and_bounded_neighbours():
    maps = [{m for m, _ in cases} for cases in (imp.training(11), imp.GATE, imp.AUDIT)]
    assert len(set.union(*maps)) == sum(map(len, maps))
    for parent in (imp.DEFAULT, tuple(d[-1] for d in imp.DOMAINS)):
        choices = imp.options(parent, set())
        for child in choices.values():
            assert (
                sum(
                    abs(d.index(a) - d.index(b))
                    for a, b, d in zip(parent, child, imp.DOMAINS, strict=True)
                )
                == 1
            )
            assert child not in imp.options(parent, {child}).values()


def test_history_and_frozen_evaluation(tmp_path, monkeypatch):
    out = tmp_path / "run"
    monkeypatch.setattr(imp, "ProcessPoolExecutor", ThreadPoolExecutor)
    monkeypatch.setattr(imp, "SEEDS", (11,))
    monkeypatch.setattr(imp, "ROUNDS", 4)
    requests = []

    def generate(model, prompt, menu, *args):
        requests.append(prompt)
        if len(requests) == 4:
            raise imp.ollama.ModelError("TIMEOUT")
        return ["carry_more_before_exit", "refuel_earlier", "invalid"][len(requests) - 1], 10, 3

    def evaluate(genes, cases):
        if cases[0][0] == "_rooms":
            assert (out / "frozen.json").exists()
            assert len(requests) == 4
        return [imp.Result(genes[1], int(genes[0] <= 30), 0, 0, 0)] * len(cases)

    monkeypatch.setattr(imp.ollama, "generate", generate)
    monkeypatch.setattr(imp, "evaluate_cases", evaluate)
    imp.run(out, imp.ollama.MODELS[0], 1)
    history = [json.loads(s) for s in (out / "history.jsonl").read_text().splitlines()]
    assert len(history) == 8
    assert [r["decision"] for r in history[:4]] == ["accept", "regression", "error", "error"]
    assert "refuel_earlier: regression" in requests[2]
    assert all(r["active"] == [30, 4, 20, 0, 0] for r in history[:4])
    assert json.loads((out / "frozen.json").read_text())["llm-11"] == [30, 4, 20, 0, 0]
    with pytest.raises(FileExistsError):
        imp.run(out, imp.ollama.MODELS[0], 1)
