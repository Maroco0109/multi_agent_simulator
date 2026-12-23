"""Phase six handoff rejects renamed evaluation layouts and is reproducible."""

import json
from pathlib import Path

import pytest


@pytest.fixture
def handoff(monkeypatch):
    monkeypatch.syspath_prepend(str(Path(__file__).resolve().parents[2] / "scripts"))
    import cooperation_handoff

    return cooperation_handoff


def test_handoff_replays_and_matches_publication(handoff):
    result = json.loads(json.dumps(handoff.build()))
    assert result == json.loads(handoff.PUBLIC.read_text())
    assert len(result["excluded"]["layouts"]) == 60
    assert len(set(result["excluded"]["episode_ids"])) == 720
    assert {x["reason"] for x in result["examples"]} == {"DELIVERED", "INSUFFICIENT_AGENTS"}
    for run in result["examples"]:
        for sample in run["samples"]:
            assert sample["schema_version"] == "cooperation.sample.v1"
            assert "outcome" not in sample["input"]
            assert "team_result_ref" not in sample["input"]


def test_relabelled_evaluation_rejected(handoff):
    excluded = json.loads(handoff.PUBLIC.read_text())["excluded"]
    layout = excluded["layouts"][0]
    for seed, digest, episode in (
        (layout["seed"], "different", "renamed"),
        (42, layout["layout_hash"], "renamed"),
        (42, "different", excluded["episode_ids"][0]),
    ):
        with pytest.raises(ValueError, match="evaluation data"):
            handoff.require_development(seed, digest, episode, excluded)
    handoff.require_development(42, "development", "development", excluded)
