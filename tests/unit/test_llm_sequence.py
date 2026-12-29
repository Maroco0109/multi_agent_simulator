"""Exercise real transport, with fixed scores and no Qwen files."""

import json
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import pytest

from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world


@pytest.fixture
def driver(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_sequence

    return llm_sequence


class Fixed:
    count_tokens = staticmethod(lambda _: 1)
    delta = staticmethod(lambda: 0)
    check_base = staticmethod(lambda: None)
    infer = staticmethod(lambda text: ([1], [0.0, 6.0, 0.0, 0.0]))
    mx = SimpleNamespace(get_peak_memory=lambda: 0)
    version = "fixture"


def monitor(out=None):
    return SimpleNamespace(out=out, sample=lambda force=False: None, samples=[], start=0)


def example(driver, seat, max_ticks=8, model=None):
    spec, state = parse_world(Path("configs/maps/cooperation_01.txt").read_text())
    spec = replace(spec, rules=replace(spec.rules, max_ticks=max_ticks))
    args = (spec, state, CooperationConfig(), seat)
    row = dict(episode_id="fixture", terrain="default", seat=seat, layout_hash="fixture")
    return driver.checked_group(model or Fixed(), monitor(), args, row, [])[0]


def test_two_steps_use_updated_menus_and_conditional_probabilities(driver):
    from llm_sequence_stats import branches, expected

    tree = example(driver, "A")
    assert tree == example(driver, "A")
    assert tree["choice"]["tick"] == 3
    assert [c["choice"]["tick"] for c in branches(tree)] == [4] * 4
    assert [len(branches(c)) for c in branches(tree)] == [3, 4, 3, 3]
    assert len(list(driver.paths(tree))) == 18
    assert tree["budget"]["goal_calls"] == 1 < tree["budget"]["goal_choices"]
    assert tree["budget"]["direction_calls"] == 20
    for mode in ("cycle", "uniform"):
        assert expected(tree, 1, mode) == pytest.approx(0.25)
        assert expected(tree, 2, mode) == pytest.approx(0.0625)
    east = branches(tree)[1]
    assert [c["outcome"]["reward"] for c in branches(east)] == [0, 1, 0, 0]
    assert branches(east)[1]["outcome"]["window"] == dict(
        terminal=False, progress=2, energy_used=6, blocks=0
    )
    assert branches(branches(tree)[0])[-1]["outcome"]["window"]["progress"] == -2


def test_terminal_block_and_no_opportunity(driver):
    from llm_sequence_stats import branches, expected

    b = example(driver, "B")
    assert all(not branches(first) for first in branches(b))
    assert branches(b)[1]["outcome"]["window"] == dict(
        terminal=True, progress=0, energy_used=3, blocks=1
    )
    assert expected(b, 2, "cycle") == expected(b, 1, "cycle") == 0
    c = example(driver, "C")
    assert not branches(c) and c["outcome"]["window"] is None
    assert expected(c, 2, "cycle") == c["outcome"]["reward"] == 1


@pytest.mark.parametrize(
    "change", ["fork", "prefix", "mask", "tick", "missing", "probability", "parent", "terminal"]
)
def test_reject_invalid_paths(driver, change):
    from llm_sequence_stats import branches

    tree = example(driver, "A")
    first = branches(tree)[0]
    second = branches(first)[0]
    if change == "fork":
        second["outcome"]["applied"][1]["fork"] = "changed"
    elif change == "prefix":
        second["outcome"]["applied"][0]["command"] = "W"
    elif change == "mask":
        first["choice"]["cycle"] = [0.25] * 4
    elif change == "tick":
        first["choice"]["tick"] += 1
    elif change == "missing":
        first["choice"]["branches"].pop()
    elif change == "probability":
        tree["choice"]["raw"].reverse()
    elif change == "parent":
        branches(tree)[1]["outcome"]["checksum"] = "changed"
    else:
        first["outcome"]["window"]["terminal"] = True
    with pytest.raises(ValueError):
        driver.validate(tree)


def test_retry_limits(driver, monkeypatch):
    calls = []

    def fail(*args):
        calls.append(1)
        raise driver.TechnicalFailure("timeout")

    monkeypatch.setattr(driver, "measure", fail)
    errors = []
    with pytest.raises(driver.TechnicalFailure):
        driver.checked_group(None, None, None, dict(episode_id="fixture"), errors)
    assert len(calls) == 2
    assert [e["attempt"] for e in errors] == [1, 2]


def test_reject_adapter_drift_and_oversize_prompts(driver):
    changed = Fixed()
    changed.delta = lambda: 1
    with pytest.raises(ValueError, match="adapter"):
        example(driver, "A", model=changed)
    changed.infer = lambda text: ([1] * 513, [0.0] * 4)
    with pytest.raises(driver.TechnicalFailure, match="budget"):
        example(driver, "A", model=changed)


def test_roundtrip_and_changed_record(driver, monkeypatch, tmp_path):
    from llm_sequence_split import generate

    config = CooperationConfig(width=10, height=10, max_ticks=8, supply_cells=2)
    rows = generate(config, 10, (set(), set(), set()))
    monkeypatch.setattr(driver, "load_panel", lambda: {r["episode_id"]: r for r in rows})
    monkeypatch.setattr(driver, "load_cooperation_config", lambda _: config)
    monkeypatch.setattr(driver, "BASE", tmp_path)
    monkeypatch.setattr(driver, "TrainingMonitor", monitor)
    monkeypatch.setattr(driver, "verify_parent", lambda: Fixed.version)
    monkeypatch.setattr(driver, "PilotPolicy", lambda *args: Fixed())
    monkeypatch.setattr(driver, "provenance", lambda: {})
    out = tmp_path / "llm066-test"
    driver.run(out.name, False)
    result = driver.read(out / "run.json")["result"]
    assert result["layouts"] == 24
    assert result["games"] == 24 + result["first_paths"] + result["second_paths"]
    assert result["budget"]["direction_calls"] == 4 * (
        24 - result["no_choice"] + result["second_menus"]
    )
    driver.run(out.name, True)
    with pytest.raises(ValueError, match="existing"):
        driver.run(out.name, False)
    path = out / "H-01.json"
    data = driver.read(path)
    data["outcome"]["checksum"] = "changed"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="replay changed"):
        driver.run(out.name, True)
    assert driver.read(path) == data
    with pytest.raises(ValueError, match="balanced"):
        driver.summarize([data] * 24)


def test_probability_mass_is_conditioned_on_the_first_move(driver):
    from llm_sequence_stats import branches, expected

    tree = example(driver, "A")
    tree["choice"]["cycle"] = [0.1, 0.6, 0.1, 0.2]
    east = branches(tree)[1]
    east["choice"]["cycle"] = [0.1, 0.3, 0.4, 0.2]
    assert expected(tree, 1, "cycle") == pytest.approx(0.6)
    assert expected(tree, 2, "cycle") == pytest.approx(0.6 * 0.3)
    # A missing second choice contributes its first return without renormalizing siblings.
    east["choice"] = None
    assert expected(tree, 2, "cycle") == pytest.approx(0.6)


def test_original_first_branch_matches_single_tick_experiment(driver):
    from llm_causal_rollout import collect
    from llm_sequence_stats import branches

    from mas_sandbox.policies.llm_goal import Choice

    spec, state = parse_world(Path("configs/maps/cooperation_01.txt").read_text())
    spec = replace(spec, rules=replace(spec.rules, max_ticks=8))
    args = spec, state, CooperationConfig(), "A"
    row = dict(episode_id="fixture", terrain="default", seat="A", layout_hash="fixture")
    old = collect(
        args,
        row,
        "fixture",
        lambda prompt: Choice(1 if 1 in prompt.labels else 0),
        Fixed.count_tokens,
        monitor().sample,
    )
    tree = example(driver, "A")
    assert tree["outcome"]["checksum"] == old["baseline"]["checksum"]
    assert [first["outcome"]["checksum"] for first in branches(tree)] == [
        b["checksum"] for b in old["states"][0]["branches"]
    ]


def test_report_highlights_singleton_strata_without_changing_decision(driver):
    from llm_carry_stats import STRATA
    from llm_sequence_review import sensitivity

    rows = [
        dict(terrain=t, seat=s, rewards=dict(two_cycle=0.1, two_uniform=0.2))
        for t, s in STRATA
        for _ in range(2)
    ]
    subset = {
        str(i): dict(**row, discordant_pairs=1, metrics=dict(progress=dict(rate=score)))
        for i, (row, score) in enumerate(zip(rows[:8:2], [1, 7 / 24, 13 / 24, 5 / 6], strict=True))
    }
    result = dict(
        per_layout=rows, proxy=dict(per_layout=subset), assessment=dict(progress_candidate=True)
    )
    check = sensitivity(result)
    assert check["singleton_strata"] == check["eligible_strata"] == 4
    assert check["unstratified_progress"] == pytest.approx(
        dict(draws=256, lower=5 / 12, upper=11 / 12)
    )
    assert check["cycle_vs_uniform"]["gain_pp"] == pytest.approx(-10)
    assert result["assessment"] == {"progress_candidate": True}
