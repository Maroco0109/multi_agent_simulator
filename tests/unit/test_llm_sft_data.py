"""SFT data contract tests with an isolated deterministic character tokenizer."""

import hashlib
import json

import pytest

from mas_sandbox.policies.llm_prompt import GOALS
from mas_sandbox.telemetry.cooperation_log import digest


class Tokenizer:
    def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
        return messages[0]["content"] + ">"

    def encode(self, text, *, add_special_tokens):
        return list(text.encode())


@pytest.fixture
def fixture(monkeypatch, tmp_path):
    monkeypatch.syspath_prepend("scripts")
    import llm_sft_data as loader

    panel = {}
    inputs, targets, audit = [], [], []
    for number in range(64):
        key = f"L6-S{number + 1:03d}"
        seat = "A"
        panel[key] = dict(episode_id=key, layout_hash=f"#{number}", seat=seat, departure=None)
        sample = digest(dict(episode_id=key, agent_id=seat, tick=1))
        label = number % 2
        text = "\nAllowed 0:EXPLORE@- 1:GATHER@1,2\nGoal:"
        tokens, ids = loader.token_ids(Tokenizer(), text)
        inputs.append(dict(sample_id=sample, text=text, tokens=tokens, labels=[0, 1]))
        targets.append(dict(sample_id=sample, label=label, token_id=ids[label]))
        audit.append(
            dict(
                episode_id=key,
                seat=seat,
                layout_hash=f"#{number}",
                ticks=1,
                decisions=[dict(sample_id=sample, tick=1, action=dict(goal=GOALS[label]))],
            )
        )
    data = {"inputs.jsonl": inputs, "targets.jsonl": targets, "audit.jsonl": audit}
    manifest_path = tmp_path / "manifest.json"
    monkeypatch.setattr(loader, "MANIFEST_PATH", manifest_path)

    def save():
        for name, rows in data.items():
            (tmp_path / name).write_text("".join(json.dumps(row) + "\n" for row in rows))
        (tmp_path / "cases.sqlite3").write_bytes(b"verified read-only snapshot fixture")
        files = {
            name: hashlib.sha256((tmp_path / name).read_bytes()).hexdigest()
            for name in loader.FILES
        }
        manifest_path.write_text(
            json.dumps(
                dict(
                    schema="llm04.v1",
                    files=files,
                    samples=64,
                    token_ids=ids,
                    panel_sha256=digest(list(panel.values())),
                )
            )
        )

    save()
    return loader, panel, data, save


def test_load_training_preserves_order_and_validates_joins(fixture, tmp_path):
    loader, panel, data, _ = fixture
    rows = loader.load_training(tmp_path, panel, Tokenizer())
    assert len(rows) == 64
    assert [row["sample_id"] for row in rows] == [row["sample_id"] for row in data["inputs.jsonl"]]
    assert [row["label"] for row in rows] == [index % 2 for index in range(64)]
    assert rows[0]["labels"] == (0, 1)
    assert set(rows[0]) == {"sample_id", "text", "tokens", "labels", "label"}


def test_reject_modified_public_snapshot(fixture, tmp_path):
    loader, panel, _, _ = fixture
    (tmp_path / "targets.jsonl").write_text("{}")
    with pytest.raises(ValueError, match="checksum"):
        loader.load_training(tmp_path, panel, Tokenizer())


@pytest.mark.parametrize("failure", ["target", "token", "mask", "teacher", "layout", "join"])
def test_reject_inconsistent_snapshot_even_if_hashes_match(fixture, tmp_path, failure):
    loader, panel, data, save = fixture
    if failure == "target":
        data["targets.jsonl"][0]["label"] = 3
    elif failure == "token":
        data["inputs.jsonl"][0]["tokens"][0] += 1
    elif failure == "mask":
        data["inputs.jsonl"][0]["labels"] = [0, 1, 2]
    elif failure == "teacher":
        data["audit.jsonl"][0]["decisions"][0]["action"]["goal"] = "GATHER"
    elif failure == "layout":
        data["audit.jsonl"][0]["layout_hash"] = "changed"
    else:
        data["targets.jsonl"].pop()
    save()
    with pytest.raises(ValueError):
        loader.load_training(tmp_path, panel, Tokenizer())


def test_reject_non_s_panel(fixture, tmp_path):
    loader, panel, _, save = fixture
    row = panel.pop("L6-S001")
    row["episode_id"] = "L6-V001"
    panel["L6-V001"] = row
    save()
    with pytest.raises(ValueError, match="panel"):
        loader.load_training(tmp_path, panel, Tokenizer())


def test_batches_partial_epoch_determinism_and_cap(fixture):
    loader, _, _, _ = fixture
    result = loader.batches(range(281))
    assert result == loader.batches(range(281))
    assert len(result) == 142
    assert len(result[70]) == len(result[-1]) == 1
    for epoch in (result[:71], result[71:]):
        assert sorted(index for batch in epoch for index in batch) == list(range(281))
    assert result[:71] != result[71:]
    assert result != loader.batches(range(281), seed=42)
    assert len(loader.batches(range(1000))) == 180
