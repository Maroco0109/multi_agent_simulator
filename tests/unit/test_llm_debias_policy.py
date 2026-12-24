"""Policy contracts without optional MLX or private inputs."""

import math
from types import SimpleNamespace

import pytest

from mas_sandbox.policies.llm_prompt import GoalPrompt


@pytest.fixture
def policy(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_debias_policy

    return llm_debias_policy


@pytest.fixture
def prompt():
    return GoalPrompt("Choose one allowed digit.\nAllowed 0:N 2:S 3:W\nDirection:", (0, 2, 3))


def test_prompt_permutation_keeps_menu_positions(policy, prompt):
    texts = policy.menus(prompt)
    assert texts[0] == prompt.text
    assert [t.splitlines()[1] for t in texts] == [
        "Allowed 0:N 2:S 3:W",
        "Allowed 1:N 3:S 0:W",
        "Allowed 2:N 0:S 1:W",
        "Allowed 3:N 1:S 2:W",
    ]
    assert (
        policy.letters(prompt) == "Choose one allowed direction letter.\nAllowed N S W\nDirection:"
    )
    with pytest.raises(ValueError, match="menu"):
        policy.menus(GoalPrompt(prompt.text, (0, 1, 3)))


def test_each_shift_normalizes_legal_actions_before_mixing(policy):
    # First component assigns nearly all mass to north, remaining three are uniform.
    # An illegal component logit is always larger than any legal logit.
    values = [[900, 1000, 0, 0], [0, 0, 1000, 0], [0, 0, 0, 1000], [1000, 0, 0, 0]]
    probs = policy.average(values, (0, 2))
    assert probs == pytest.approx((0.625, 0, 0.375, 0))
    with pytest.raises(ValueError):
        policy.average(values[:-1], (0, 2))
    with pytest.raises(ValueError):
        policy.average([[math.nan] * 4] * 4, (0, 2))


def test_mixture_and_uniform_sample_physical_directions(policy, prompt):
    calls = []

    def infer(text):
        calls.append(text)
        return [len(calls)], [1.0, 7.0, 0.0, -1.0]

    model = SimpleNamespace(infer=infer, count_tokens=len, version="M3")
    cycle = policy.Selector(model, "cycle").draw(prompt, 0.35)
    assert calls == policy.menus(prompt)
    assert cycle["tokens"] == {"inputs": [[1], [2], [3], [4]], "legal": [0, 2, 3]}
    probs = policy.average(cycle["digit_logits"], prompt.labels)
    assert cycle["probabilities"] == pytest.approx(probs)
    assert cycle["log_probability"] == pytest.approx(math.log(probs[cycle["label"]]))
    uniform = policy.Selector(model, "uniform").draw(prompt, 0.35)
    assert len(calls) == 4 and uniform["label"] == 2
    assert uniform["probabilities"] == pytest.approx([1 / 3, 0, 1 / 3, 1 / 3])
    with pytest.raises(ValueError):
        policy.Selector(model, "bad")


def test_letter_ids_check_actual_continuation_boundary(policy, monkeypatch):
    monkeypatch.setattr(policy, "render", lambda tok, text: text + "!")
    monkeypatch.setattr(policy, "encode", lambda tok, text: list(text.encode()))
    tokens, ids = policy.letter_ids(None, "map")
    assert tokens == list(b"map!") and ids == list(b"NESW")
    monkeypatch.setattr(policy, "encode", lambda tok, text: [0] * len(text))
    with pytest.raises(ValueError, match="ambiguous"):
        policy.letter_ids(None, "map")
    monkeypatch.setattr(
        policy, "encode", lambda tok, text: [1, 2] if text.endswith("!") else [1, 3, 4]
    )
    with pytest.raises(ValueError, match="single"):
        policy.letter_ids(None, "map")


def test_disentangle_gradient_signal_and_delivery(policy):
    from llm_debias import assessment

    stats = {
        "arms": {arm: {"groups": {"mixed": 1}} for arm in policy.ARMS},
        "paired": {
            key: dict(gain_pp=5, lower_pp=1) for key in ("cycle_vs_raw", "cycle_vs_uniform")
        },
    }
    groups = [dict(kind="mixed", episode_id="e1")]
    proof = dict(step=1, episode_id="e1", grad_norm=1.0, delta=0.1)
    assert assessment(stats, groups, proof) == dict(
        signal=False, gradient_verified=True, delivery=True
    )
    stats["arms"]["cycle"]["groups"]["mixed"] = 3
    stats["paired"]["cycle_vs_uniform"]["lower_pp"] = 0
    assert assessment(stats, groups, None) == dict(
        signal=True, gradient_verified=False, delivery=False
    )
    stats["arms"]["raw"]["groups"]["mixed"] = 3
    assert not assessment(stats, groups, proof)["signal"]
    assert not assessment(stats, groups, dict(proof, grad_norm=math.inf))["gradient_verified"]


def test_group_failure_retries_exactly_once_and_discards_partial_arms(policy, monkeypatch):
    import llm_debias as driver

    calls = []

    def fail(model, args, row, arm, *rest):
        calls.append(arm)
        if arm == "cycle":
            raise driver.TechnicalFailure("timeout")
        return {}

    monkeypatch.setattr(driver, "group", fail)
    monkeypatch.setattr(driver, "trajectory", lambda *a: None)
    errors = []
    with pytest.raises(driver.TechnicalFailure):
        driver.collect(
            None, None, None, dict(episode_id="demo"), dict.fromkeys(("rule", *policy.ARMS)), errors
        )
    assert calls == ["raw", "cycle"] * 2
    assert [e["attempt"] for e in errors] == [1, 2]


def test_rejects_overwrite_and_changed_contract_before_inference(policy, monkeypatch, tmp_path):
    import llm_debias as driver

    monkeypatch.setattr(driver, "BASE", tmp_path)
    monkeypatch.setattr(driver, "TrainingMonitor", lambda out: None)
    monkeypatch.setattr(driver, "verify_parent", lambda: "M3")
    monkeypatch.setattr(driver, "load_panel", lambda: {})
    monkeypatch.setattr(driver, "audit", lambda *args: pytest.fail("must check contract first"))
    run = tmp_path / "llm063-sample"
    run.mkdir()
    artifact = run / "run.json"
    original = '{"contract":{"adapter":"stale"}}'
    artifact.write_text(original)
    with pytest.raises(ValueError, match="existing run"):
        driver.run(run.name)
    with pytest.raises(ValueError, match="contract"):
        driver.run(run.name, check=True)
    assert artifact.read_text() == original


def test_replay_detects_changed_group_without_rewriting_it(policy, monkeypatch, tmp_path):
    import llm_debias as driver

    monkeypatch.setattr(driver, "load_cooperation_config", lambda path: None)
    monkeypatch.setattr(driver, "world", lambda *args: None)
    monkeypatch.setattr(driver, "collect", lambda *args: {"raw": {"kind": "mixed"}})
    path = tmp_path / "group-01.json"
    original = '{"raw":{"kind":"tied"}}'
    path.write_text(original)
    with pytest.raises(ValueError, match="replay changed at layout 1"):
        driver.collect_panel(
            SimpleNamespace(delta=lambda: 0), {"first": {}}, None, tmp_path, True, [], {}
        )
    assert path.read_text() == original
