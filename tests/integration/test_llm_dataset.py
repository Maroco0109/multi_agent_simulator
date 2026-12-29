"""LLM-04: real rule decisions on a fixed fixture; no private panels or model files."""

import json
from pathlib import Path

import pytest

from mas_sandbox.runner.cooperation_study import layout_hash
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world


class Tokenizer:
    def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
        return messages[0]["content"] + ">"

    def encode(self, text, *, add_special_tokens):
        return list(text.encode())


@pytest.fixture
def data(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend("scripts")
    import cooperation_handoff as handoff
    import llm_dataset as cli
    import llm_teacher as teacher

    spec, state = parse_world(Path("configs/maps/cooperation_01.txt").read_text())
    row = dict(
        episode_id="L6-S001",
        layout_hash=layout_hash(spec, state),
        seed=spec.seed,
        terrain="default",
        seat="A",
        departure=None,
    )
    panel = {row["episode_id"]: row}
    exporter = handoff.DevelopmentExporter.__new__(handoff.DevelopmentExporter)
    exporter.config = CooperationConfig()
    exporter.excluded = dict(layouts=[], episode_ids=[])
    for module in (teacher, handoff):
        monkeypatch.setattr(module, "generate_world", lambda *_: (spec, state))
    monkeypatch.setattr(cli, "BASE", tmp_path)
    monkeypatch.setattr(cli, "DevelopmentExporter", lambda: exporter)
    monkeypatch.setattr(cli, "local_tokenizer", Tokenizer)
    monkeypatch.setattr(cli, "versions", lambda: {})
    monkeypatch.setattr(cli, "provenance", lambda: {})
    monkeypatch.setattr(
        cli, "snapshot", lambda _: dict(pressure=1, swap_mib=0, free_mib=30000, peak_rss_mib=5)
    )

    def load(source, purpose):
        assert source == tmp_path / "sample" and purpose in ("sft", "retrieval")
        return panel

    monkeypatch.setattr(cli, "load_panel", load)
    return cli, teacher, panel, row, exporter


def test_tiny_s_replays_and_keeps_teacher_and_outcome_out_of_input(data, monkeypatch, tmp_path):
    cli, teacher, panel, row, exporter = data
    with pytest.raises(ValueError, match="insufficient SFT"):
        cli.main("sample", "tiny", False)
    assert not (tmp_path / "tiny").exists()
    monkeypatch.setattr(cli, "coverage", lambda targets, episodes: dict(samples=len(targets)))
    cli.main("sample", "tiny", False)
    out = tmp_path / "tiny"
    cli.main("sample", "tiny", True)
    with pytest.raises(ValueError, match="existing"):
        cli.main("sample", "tiny", False)
    observation, target, audit = [
        json.loads((out / name).read_text().splitlines()[0]) for name in cli.FILES
    ]
    assert set(observation) == {"sample_id", "text", "tokens", "labels"}
    assert set(target) == {"sample_id", "label", "token_id"}
    assert observation["sample_id"] == target["sample_id"] == audit["decisions"][0]["sample_id"]
    assert target["label"] == 1 and target["token_id"] == ord("1")
    assert audit["decisions"][0]["action"]["goal"] == "GATHER"
    assert all(
        field not in observation["text"]
        for field in ("L6-S", "team_result", "Earlier", "DELIVERED")
    )
    targets = out / "targets.jsonl"
    targets.write_text(targets.read_text().replace('"label":1', '"label":2', 1))
    with pytest.raises(ValueError, match="teacher replay"):
        cli.main("sample", "tiny", True)


def test_change_teacher_action_is_rejected(data, monkeypatch):
    cli, teacher, panel, row, exporter = data
    original = exporter.samples

    def altered(*args, **kwargs):
        for sample in original(*args, **kwargs):
            if sample["key"]["tick"] == 1 and sample["key"]["agent_id"] == "A":
                sample["action"]["goal"] = "SUPPORT"
            yield sample

    monkeypatch.setattr(exporter, "samples", altered)
    with pytest.raises(ValueError, match="action mismatch"):
        teacher.extract(exporter, panel, row, Tokenizer(), [48, 49, 50, 51])


def test_non_member_and_renamed_world_rejected_before_recording(data, monkeypatch):
    cli, teacher, panel, row, exporter = data
    monkeypatch.setattr(
        teacher, "record_cooperation", lambda *_: pytest.fail("recorded before approval")
    )
    for change in (dict(episode_id="L6-V001"), dict(seed=654), dict(departure="C"), dict(seat="C")):
        with pytest.raises(ValueError):
            teacher.extract(exporter, panel, {**row, **change}, Tokenizer(), [48, 49, 50, 51])


def test_diversity_gate_and_zero_choice_episodes(data):
    cli, teacher, *_ = data
    targets = [dict(label=i % 2) for i in range(64)]
    assert teacher.coverage(targets, [dict(decisions=[])])["examples_per_episode"] == {"0": 1}
    for batch in (targets[:63], targets[:1] * 64):
        with pytest.raises(ValueError, match="diversity"):
            teacher.coverage(batch, [])


def test_retrieval_budget_preserves_current_observation(data):
    cli, *_ = data
    text = "View\nAllowed 0 1 2\nMemory " + " ".join(["near"] * 88 + ["far"]) + "\nGoal:"
    hit = dict(
        features=dict(event="cargo", energy=5, peer_count=1, supply_count=0, cargo_report=1),
        label=2,
    )
    augmented, cost = cli.with_example(text, hit, Tokenizer())
    assert cost > 0 and len(augmented) + 1 <= 512 and "Earlier cargo" in augmented
    assert augmented.startswith("View\nAllowed 0 1 2") and augmented.endswith("\nGoal:")
    assert "near" in augmented and "far" not in augmented
    assert cli.with_example(text, None, Tokenizer()) == (text, 0)
    full = "x" * 480 + "\nMemory -\nGoal:"
    assert cli.with_example(full, hit, Tokenizer()) == (full, 0)
