"""Exercise final-validation accounting without loading private panels or MLX."""

import json
from pathlib import Path

import pytest

from mas_sandbox.runner.cooperation_study import layout_hash
from mas_sandbox.scenarios.cooperation_maps import parse_world


@pytest.fixture
def validator(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend("scripts")
    import llm_frozen
    import llm_sft_validation as module

    spec, state = parse_world(Path("configs/maps/cooperation_01.txt").read_text())
    row = dict(
        episode_id="fixture",
        seat="A",
        seed=spec.seed,
        terrain="fixture",
        layout_hash=layout_hash(spec, state),
    )

    def load_panel(path, purpose):
        assert path == tmp_path / "llm01-v1"
        assert purpose == "validation"
        return {"fixture": row}

    monkeypatch.setattr(module, "BASE", tmp_path)
    monkeypatch.setattr(module, "load_panel", load_panel)
    monkeypatch.setattr(llm_frozen, "generate_world", lambda *_: (spec, state))

    class Model:
        def infer(self, text):
            return list(text.encode()), [0.0, 3.0, 2.0, 1.0]

        def count_tokens(self, text):
            return len(text)

    class Monitor:
        calls = 0

        def sample(self):
            self.calls += 1

    return module, Model(), Monitor()


def test_validation_has_teacher_and_live_metrics(validator):
    module, model, monitor = validator
    report = module.validate(model, monitor, timeout_s=1)
    json.dumps(report, allow_nan=False)
    assert report["games"] == 1
    assert report["teacher"]["correct"] == report["teacher"]["n"]
    assert report["teacher"]["gather_accuracy"] == 1
    assert report["live"]["choices"] == {"1": 1}
    assert report["live"]["fallbacks"] == {}
    assert report["paired"]["ties"] == 1
    assert report["records"][0]["live"]["decisions"][0]["prompt_hash"]
    assert monitor.calls >= 3


def test_timeout_counts_attempt_and_fallback(validator, monkeypatch):
    module, model, monitor = validator
    predict = module.predict

    def slow(*args):
        return {**predict(*args), "seconds": 2.0}

    monkeypatch.setattr(module, "predict", slow)
    report = module.validate(model, monitor, timeout_s=1)
    assert report["teacher"]["correct"] == report["teacher"]["n"]
    live = report["live"]
    assert live["fallbacks"] == {"timeout": live["opportunities"]}
    assert live["choices"] == {}
    assert live["latency_s"]["p95"] == 2.0
    assert report["records"][0]["live"]["decisions"][0]["executed"]["goal"] == "GATHER"


@pytest.mark.parametrize("timeout", [0, -1, float("inf"), float("nan")])
def test_invalid_timeout(validator, timeout):
    module, model, monitor = validator
    with pytest.raises(ValueError, match="timeout"):
        module.validate(model, monitor, timeout)


def test_no_choice_game_remains_in_delivery_denominator(validator, monkeypatch):
    module, model, monitor = validator
    simulate = module.simulate

    def no_inference(_):
        pytest.fail("unexpected inference in no-choice game")

    monkeypatch.setattr(model, "infer", no_inference)

    # A fixture with no opportunities should never invoke the supplied selector.
    def no_choices(*args, **kwargs):
        frames, agent = simulate(*args[:4], None, **kwargs)
        agent.opportunities.clear()
        return frames, agent

    monkeypatch.setattr(module, "simulate", no_choices)
    report = module.validate(model, monitor, 1)
    assert report["games"] == 1
    assert report["live"]["no_choice"] == 1
    assert report["reference"]["no_choice"] == 1
    assert report["teacher"]["accuracy"] is None
    assert report["live"]["latency_s"] is None
