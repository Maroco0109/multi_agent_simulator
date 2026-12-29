"""LLM-01 resource limits and model readiness."""

import json
import subprocess

import pytest


@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_resources

    return llm_resources


@pytest.mark.parametrize("models", [[], ["gemma3:12b"], None])
def test_snapshot_separates_model_readiness(module, monkeypatch, tmp_path, models):
    monkeypatch.setattr(module.sys, "platform", "darwin")
    monkeypatch.setattr(module, "resources", lambda root: {"pressure": 1, "swap_mib": 200})
    monkeypatch.setattr(
        module,
        "sysctl",
        lambda name: {
            "machdep.cpu.brand_string": "Apple M5",
            "hw.physicalcpu": "10",
            "hw.memsize": str(24 * 2**30),
        }[name],
    )
    monkeypatch.setattr(module, "resident_models", lambda: models)
    monkeypatch.setattr(
        module.shutil, "disk_usage", lambda root: type("Disk", (), {"free": 30 * 2**30})()
    )
    sample = module.snapshot(tmp_path)
    assert json.loads(json.dumps(sample)) == sample
    assert sample["cpu"] == "Apple M5"
    assert sample["ram_bytes"] == 24 * 2**30
    assert sample["ollama_models"] == models
    assert sample["model_ready"] == (models == [])
    module.guard(sample, sample, 0, 0)


def test_unavailable_measurements_fail_closed(module, monkeypatch, tmp_path):
    monkeypatch.setattr(module.sys, "platform", "darwin")

    def missing(*args, **kwargs):
        raise subprocess.TimeoutExpired("local command", 5)

    monkeypatch.setattr(module, "resources", missing)
    monkeypatch.setattr(module.subprocess, "check_output", missing)
    sample = module.snapshot(tmp_path)
    assert sample["ollama_models"] is None
    assert sample["model_ready"] is False
    with pytest.raises(RuntimeError, match="Cannot measure"):
        module.guard(sample, sample, 0, 0)


@pytest.mark.parametrize(
    ("change", "seconds", "size", "error"),
    [
        ({"pressure": 2}, 0, 0, "memory"),
        ({"swap_mib": 1224}, 0, 0, "memory"),
        ({"free_mib": 20479}, 0, 0, "disk"),
        ({"peak_rss_mib": 12288}, 0, 0, "RSS"),
        ({}, 1800, 0, "time"),
        ({}, 0, 2**31, "disk"),
    ],
)
def test_budget_boundaries(module, change, seconds, size, error):
    initial = {"pressure": 1, "swap_mib": 200, "free_mib": 20480, "peak_rss_mib": 123}
    with pytest.raises(RuntimeError, match=error):
        module.guard(initial, {**initial, **change}, seconds, size)


def test_parse_resident_models(module, monkeypatch):
    monkeypatch.setattr(
        module.subprocess,
        "check_output",
        lambda *args, **kwargs: "NAME ID SIZE\ngemma3:12b 123 7GB\n",
    )
    assert module.resident_models() == ["gemma3:12b"]
    monkeypatch.setattr(module.subprocess, "check_output", lambda *args, **kwargs: "bad output")
    assert module.resident_models() is None
