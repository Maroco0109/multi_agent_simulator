import hashlib
import json
from pathlib import Path

import pytest


@pytest.fixture
def models(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import mm_models

    return mm_models


def test_missing_and_changed_artifact_fail_before_load(models, tmp_path):
    path = tmp_path / "A-11.json"
    assert models.inspect(path, "q", "expected")["status"] == "missing"
    path.write_text("not json")
    row = models.inspect(path, "q", "expected")
    assert row["status"] == "hash_mismatch" and row["bytes"] == 8


def test_loaded_q_metadata_and_seed_mismatch(models, tmp_path):
    from mas_sandbox.rl.qlearning import QLearner

    path = tmp_path / "A-11.json"
    QLearner(seed=11, version=2).save(path)
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    row = models.inspect(path, "q", digest)
    assert row["status"] == "verified" and row["seed"] == 11
    raw = json.loads(path.read_text())
    raw["seed"] = 22
    path.write_text(json.dumps(raw))
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    assert models.inspect(path, "q", digest)["status"] == "config_mismatch"


def test_legacy_q_is_classified_without_modification(models, tmp_path):
    path = tmp_path / "old.json"
    path.write_text('{"version":1,"table":{},"seed":42,"episodes":0}')
    original = path.read_bytes()
    assert models.inspect(path, "legacy_q")["status"] == "unsupported"
    assert path.read_bytes() == original


def test_inventory_keeps_missing_rows_and_sources(models, monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)
    docs = Path("docs/experiments")
    docs.mkdir(parents=True)
    (docs / "19-tiny-manifest.json").write_text(json.dumps({"checkpoints": {"A-11": "a"}}))
    (docs / "19-race-manifest.json").write_text(json.dumps({"checkpoints": {"runs/none.pt": "b"}}))
    rows = models.inventory()
    assert len(rows) == 5 and all(r["status"] == "missing" for r in rows)
    assert rows[0]["source"] == str(docs / "19-tiny-manifest.json")


@pytest.mark.parametrize("content", ["{", "[]", '{"version":1}'])
def test_corrupt_file_is_not_treated_as_supported_legacy_exception(models, tmp_path, content):
    path = tmp_path / "old.json"
    path.write_text(content)
    assert models.inspect(path, "legacy_q")["status"] == "invalid"
