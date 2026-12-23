from dataclasses import replace
from pathlib import Path

import pytest

from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world
from mas_sandbox.telemetry.cooperation_samples import INPUT_FIELDS, extract_samples
from mas_sandbox.telemetry.recorder import record_cooperation

MAP = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"


@pytest.fixture
def run(tmp_path):
    spec, initial = parse_world(MAP.read_text())
    return record_cooperation(
        tmp_path / "run", spec, initial, CooperationConfig(), "E", {7: ("B",)}
    )


def test_samples_have_only_policy_input_and_separate_outcomes(run):
    samples = list(extract_samples(run, "development/fixed"))
    assert len(samples) == sum(len(f.views) for f in run.frames)
    assert len({tuple(s["key"].values()) for s in samples}) == len(samples)
    assert all(set(s["input"]) == set(INPUT_FIELDS) for s in samples)
    assert all("team_result_ref" not in s["input"] for s in samples)
    assert all(s["outcome"]["team_result_ref"] == "development/fixed" for s in samples)
    assert not any(s["key"]["agent_id"] == "B" and s["key"]["tick"] >= 7 for s in samples)


def test_evaluation_is_blocked(run):
    with pytest.raises(ValueError, match="evaluation"):
        list(extract_samples(run, "heldout", split="evaluation"))
    with pytest.raises(ValueError, match="evaluation"):
        list(extract_samples(run, "heldout", excluded_episode_ids=frozenset({"heldout"})))


def test_missing_decision_link_is_rejected(run):
    first = replace(run.frames[0], decisions={})
    with pytest.raises(ValueError, match="decision link"):
        list(extract_samples(replace(run, frames=(first, *run.frames[1:])), "dev"))


def test_missing_message_link_is_rejected(run):
    first = replace(run.frames[0], radio=replace(run.frames[0].radio, pending=()))
    with pytest.raises(ValueError, match="message link"):
        list(extract_samples(replace(run, frames=(first, *run.frames[1:])), "dev"))


def test_hidden_state_does_not_change_policy_inputs(run):
    changed = replace(run.frames[-1], state=replace(run.frames[-1].state, reason="TIMEOUT"))
    second = replace(run, frames=(*run.frames[:-1], changed))
    a = list(extract_samples(run, "dev"))
    b = list(extract_samples(second, "dev"))
    assert [s["input"] for s in a] == [s["input"] for s in b]
