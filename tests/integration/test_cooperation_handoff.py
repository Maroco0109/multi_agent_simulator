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


def test_export_checks_actual_record_before_yielding(handoff, tmp_path):
    from dataclasses import replace

    from mas_sandbox.scenarios.cooperation_maps import generate_world
    from mas_sandbox.telemetry.recorder import record_cooperation

    exporter = handoff.DevelopmentExporter()
    layout = exporter.excluded["layouts"][0]
    spec, initial = generate_world(exporter.config, layout["seed"], layout["terrain"])
    held_out = record_cooperation(tmp_path / "renamed", spec, initial, exporter.config, "B")
    with pytest.raises(ValueError, match="evaluation data"):
        next(exporter.samples(held_out, "new-id", terrain=layout["terrain"], group="B"))

    # Keep the grid but replace the seed. It no longer matches the generated development run.
    disguised = replace(held_out, spec=replace(spec, seed=42))
    with pytest.raises(ValueError, match="layout"):
        next(exporter.samples(disguised, "new-id", terrain="default", group="B"))


def test_export_requires_policy_agreement_even_on_last_tick(handoff, tmp_path):
    from dataclasses import replace

    from mas_sandbox.scenarios.cooperation_maps import generate_world
    from mas_sandbox.telemetry.recorder import record_cooperation

    exporter = handoff.DevelopmentExporter()
    spec, initial = generate_world(exporter.config, 42, "rooms")
    run = record_cooperation(tmp_path / "new", spec, initial, exporter.config, "E")
    last = run.frames[-1]
    views = dict(last.views)
    seat = next(iter(views))
    views[seat] = replace(views[seat], assignment="IMPOSSIBLE")
    edited = replace(run, frames=(*run.frames[:-1], replace(last, views=views)))
    with pytest.raises(ValueError, match="policy"):
        next(exporter.samples(edited, "dev", terrain="rooms", group="E"))
