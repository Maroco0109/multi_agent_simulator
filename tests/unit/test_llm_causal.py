"""Single-tick causal controls with real transport and no model dependencies."""

import json
from dataclasses import replace
from time import monotonic
from types import SimpleNamespace

import pytest

from mas_sandbox.core.models import Direction
from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.runner.cooperation_study import layout_hash
from mas_sandbox.runner.llm_goal import simulate
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world
from mas_sandbox.telemetry.cooperation_log import digest, event

LONG = """
#####################
#...................#
#A$...............E.#
#.B.................#
#.................C.#
#####################
"""


@pytest.fixture
def driver(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_causal

    return llm_causal


def select(prompt):
    return Choice(1 if 1 in prompt.labels else 0, -0.5)


@pytest.fixture
def params(driver):
    spec, initial = parse_world(LONG)
    spec = replace(spec, rules=replace(spec.rules, max_ticks=25))
    return (spec, initial, CooperationConfig(), "A"), "fixture", select, len, lambda: None


def test_public_smoke_never_opens_a_model_or_panel(driver, monkeypatch):
    for key in ("verify_parent", "PilotPolicy", "TrainingMonitor", "load_panel"):
        monkeypatch.setattr(driver, key, lambda *args: pytest.fail("private access"))
    driver.smoke()


def test_three_independent_forks_match_unmodified_runner(params, monkeypatch):
    import llm_causal_rollout as rollout

    args, key, *_ = params
    spec, _, _, seat = args
    reference, _ = simulate(*args, select, count_tokens=len)
    expected = digest((key, seat, spec.seed))
    for i, frame in enumerate(reference, 1):
        expected = event(frame, i, key, expected)["checksum"]
    baseline, points = rollout.trajectory(*params)
    assert baseline["checksum"] == expected
    assert [p["tick"] for p in points] == [3, 8, 13]
    assert points[-1]["allowed"] == ["N", "E", "W"]
    for point in points:
        same, additional = rollout.trajectory(*params, (point, point["original"]))
        assert not additional
        assert all(same[k] == v for k, v in baseline.items())

    frames = []
    original = rollout.resolve_turn

    def capture(*args):
        frame = original(*args)
        frames.append(frame)
        return frame

    monkeypatch.setattr(rollout, "resolve_turn", capture)
    branch, extra = rollout.trajectory(*params, (points[1], "N"))
    assert not extra and branch["tick"] == 8
    assert frames[:7] == list(reference[:7])
    step = reference[7]
    for name, decision in step.decisions.items():
        expected = replace(decision, command=Direction.N) if name in ("A", "B") else decision
        assert frames[7].decisions[name] == expected
    assert frames[7].radio == step.radio
    assert branch["checksum"] != baseline["checksum"]
    # After the intervention each seat executes its own proposal on its new path.
    assert len(frames) > 8


def test_rejects_drift_illegal_and_missing_intervention(params):
    from llm_causal_rollout import trajectory

    _, points = trajectory(*params)
    with pytest.raises(ValueError, match="fork mismatch"):
        trajectory(*params, (dict(points[0], fork="changed"), "E"))
    with pytest.raises(ValueError, match="outside"):
        trajectory(*params, (points[-1], "S"))
    with pytest.raises(ValueError, match="ended before"):
        trajectory(*params, (dict(points[0], tick=50), "N"))
    with pytest.raises(ValueError, match="fork mismatch"):
        trajectory(
            params[0],
            params[1],
            lambda p: Choice(select(p).label, -0.7),
            *params[3:],
            (points[0], "E"),
        )


def test_rejects_technical_fallback_before_counting_rewards(params):
    from llm_causal_rollout import trajectory
    from llm_rollout import TechnicalFailure

    with pytest.raises(TechnicalFailure, match="invalid_label"):
        trajectory(*params[:2], lambda _: Choice(999), *params[3:])


class FixedPolicy:
    def __init__(self, path, version):
        self.version = version
        self.mx = SimpleNamespace(get_peak_memory=lambda: 0)

    count_tokens = staticmethod(lambda text: 1)
    infer = staticmethod(lambda text: ([1], [0.0, 3.0, 2.0, 1.0]))
    delta = staticmethod(lambda: 0)
    check_base = staticmethod(lambda: None)


@pytest.fixture
def sandbox(driver, monkeypatch, tmp_path):
    # Temporary identities only. Real F generation, model files and MLX are never accessed.
    from llm_causal_split import generate

    config = CooperationConfig(width=10, height=10, max_ticks=8, supply_cells=2)
    rows = generate(config, 64, (set(), set(), set()))
    panel = {row["episode_id"]: row for row in rows}
    monkeypatch.setattr(driver, "BASE", tmp_path)
    monkeypatch.setattr(driver, "load_panel", lambda: panel)
    monkeypatch.setattr(driver, "load_cooperation_config", lambda path: config)
    monkeypatch.setattr(driver, "verify_parent", lambda: "fixture")
    monkeypatch.setattr(driver, "PilotPolicy", FixedPolicy)
    monkeypatch.setattr(driver, "provenance", lambda: {})
    monkeypatch.setattr(driver, "fingerprints", lambda *args: {"fixture": "fixed"})
    monkeypatch.setattr(
        driver,
        "TrainingMonitor",
        lambda out: SimpleNamespace(start=monotonic(), samples=[], sample=lambda force=False: None),
    )
    return tmp_path / "llm064-test"


def test_collect_replay_and_tamper_detection(driver, sandbox, monkeypatch):
    driver.run(sandbox.name, False)
    result = driver.read(sandbox / "run.json")["result"]
    assert 24 < result["games"] <= 312
    assert result["goal_tokens"] == result["goal_calls"] > 0
    assert len(list(sandbox.glob("group-*.json"))) == 24
    driver.run(sandbox.name, True)
    with pytest.raises(ValueError, match="existing run"):
        driver.run(sandbox.name, False)
    group = sandbox / "group-01.json"
    data = driver.read(group)
    data["baseline"]["checksum"] = "changed"
    group.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="replay mismatch"):
        driver.run(sandbox.name, True)
    assert driver.read(group) == data and not (sandbox / "failure.json").exists()
    monkeypatch.setattr(driver, "verify_parent", lambda: "other")
    with pytest.raises(ValueError, match="changed causal"):
        driver.run(sandbox.name, True)


def test_resource_stop_precedes_model_and_output(driver, monkeypatch, tmp_path):
    def stop(out):
        raise RuntimeError("memory budget exceeded")

    monkeypatch.setattr(driver, "BASE", tmp_path)
    monkeypatch.setattr(driver, "TrainingMonitor", stop)
    monkeypatch.setattr(driver, "verify_parent", lambda: pytest.fail("model access"))
    with pytest.raises(RuntimeError, match="memory budget"):
        driver.run("llm064-test", False)
    assert not list(tmp_path.iterdir())


@pytest.mark.parametrize("mode", ["timeout", "overflow"])
def test_two_technical_failures_abort_without_result(driver, sandbox, monkeypatch, mode):
    def fail(model, prompt):
        return dict(tokens=[1] * (513 if mode == "overflow" else 1), seconds=1)

    monkeypatch.setattr(driver, "predict", fail)
    with pytest.raises(driver.TechnicalFailure):
        driver.run(sandbox.name, False)
    failure = driver.read(sandbox / "failure.json")
    assert [e["attempt"] for e in failure["errors"]] == [1, 2]
    assert failure["errors"][0]["episode_id"] == failure["errors"][1]["episode_id"]
    assert not (sandbox / "run.json").exists()


def test_recovered_timeout_has_separate_costs(driver, params, monkeypatch):
    args = params[0]
    row = dict(
        episode_id="fixture", seat=args[-1], terrain="fixture", layout_hash=layout_hash(*args[:2])
    )
    predict = driver.predict
    calls = []

    def once(model, prompt):
        calls.append(prompt)
        result = predict(model, prompt)
        if len(calls) == 2:
            result["seconds"] = 1
        return result

    monkeypatch.setattr(driver, "predict", once)
    times, errors = [], []
    group = driver.checked_group(
        FixedPolicy(None, "fixture"), SimpleNamespace(sample=lambda: None), args, row, times, errors
    )
    assert len(errors) == 1 and errors[0]["calls"] == 2
    assert calls[0] == calls[2]
    assert len(times) == group["goal_tokens"] == len(calls) - 2
