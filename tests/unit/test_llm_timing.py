"""End-to-end timing probes without loading private data or MLX."""

import json
from types import SimpleNamespace

import pytest

from mas_sandbox.policies.llm_prompt import GoalPrompt
from mas_sandbox.scenarios.cooperation import CooperationConfig


@pytest.fixture
def driver(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_timing

    return llm_timing


class Fixed:
    count_tokens = staticmethod(lambda _: 1)
    delta = staticmethod(lambda: 0)
    check_base = staticmethod(lambda: None)
    infer = staticmethod(lambda text: ([1], [0.0, 6.0, 0.0, 0.0]))
    mx = SimpleNamespace(get_peak_memory=lambda: 0)
    version = "fixture"


def test_probe_shares_forward_pass_and_masks_directions(driver):
    from llm_timing_probe import probe

    prompt = GoalPrompt(
        "Choose one allowed digit.\nAllowed 0:N 1:E 2:S 3:W\nDirection:", (0, 1, 2, 3)
    )
    times = dict(direction=[], direction_tokens=0)
    calls = []

    def infer(text):
        calls.append(text)
        return Fixed.infer(text)

    result = probe(SimpleNamespace(infer=infer), prompt, times)
    assert calls[0] == prompt.text and len(set(calls)) == len(calls) == 4
    assert result["raw"][1] > 0.99
    assert result["cycle"] == pytest.approx([0.25] * 4)
    assert times["direction_tokens"] == 4 and len(times["direction"]) == 1
    masked = GoalPrompt("Choose one allowed digit.\nAllowed 1:E 2:S\nDirection:", (1, 2))
    result = probe(Fixed(), masked, times)
    assert result["raw"][0] == result["cycle"][3] == 0


def test_combined_timeout_applies_to_four_forwards(driver, monkeypatch):
    import llm_timing_probe as mod

    prompt = GoalPrompt("Choose one allowed digit.\nAllowed 1:E 2:S\nDirection:", (1, 2))
    monkeypatch.setattr(mod, "perf_counter", iter([1.0, 1.0 + mod.TIMEOUT + 0.001]).__next__)
    with pytest.raises(mod.TechnicalFailure, match="timeout"):
        mod.probe(Fixed(), prompt, dict(direction=[], direction_tokens=0))


def test_technical_failure_retries_once_but_never_retries_drift(driver, monkeypatch):
    import llm_timing_probe as mod

    for error, attempts in ((mod.TechnicalFailure, 2), (ValueError, 1)):
        calls, errors = [], []

        def fail(*args, exc=error, log=calls):
            log.append(args[-1])
            raise exc("failure")

        monkeypatch.setattr(mod, "measure", fail)
        with pytest.raises(error):
            mod.checked_group(None, None, None, dict(episode_id="sample"), None, errors)
        assert len(calls) == attempts
        assert len(errors) == (2 if attempts == 2 else 0)


@pytest.fixture
def experiment(driver, monkeypatch, tmp_path):
    config = CooperationConfig(width=10, height=10, max_ticks=8, supply_cells=2)
    f = driver.prior.generate(config, 10, (set(), set(), set()))
    g = driver.fresh.generate(config, 11, [{r[k] for r in f} for k in driver.prior.IDENTITIES])
    panels = {key: {r["episode_id"]: r for r in rows} for key, rows in (("F", f), ("G", g))}
    monitor = SimpleNamespace(sample=lambda force=False: None, samples=[], start=0)
    original = {}
    for key, row in panels["F"].items():
        args = driver.world(config, panels["F"], row)
        original[key] = driver.causal.checked_group(Fixed(), monitor, args, row, [], [])
    monkeypatch.setattr(driver.prior, "load_panel", lambda: panels["F"])
    monkeypatch.setattr(driver.fresh, "load_panel", lambda: panels["G"])
    monkeypatch.setattr(driver, "load_cooperation_config", lambda _: config)
    monkeypatch.setattr(driver, "BASE", tmp_path)
    monkeypatch.setattr(driver, "verify_parent", lambda: Fixed.version)
    monkeypatch.setattr(driver, "PilotPolicy", lambda *a: Fixed())
    monkeypatch.setattr(driver, "references", lambda _: original)
    monkeypatch.setattr(driver, "provenance", lambda: {})
    monkeypatch.setattr(driver, "fingerprints", lambda *a: {})
    monkeypatch.setattr(
        driver, "TrainingMonitor", lambda out: SimpleNamespace(out=out, **vars(monitor))
    )
    return tmp_path / "llm065-test", original


def test_runs_paired_panels_and_rejects_tampered_output(driver, experiment):
    out, _ = experiment
    driver.run(out.name, False)
    result = driver.read(out / "run.json")["result"]
    assert result["F"]["assessment"]["timing_improves"] is None
    for r in result.values():
        assert r["budget"]["direction_calls"] == r["states"] * 4
        assert r["budget"]["baseline_replays"] == 24
    assert sum(r["states"] for r in result.values()) > 0
    driver.run(out.name, True)
    with pytest.raises(ValueError, match="existing"):
        driver.run(out.name, False)
    path = out / "F-01.json"
    data = driver.read(path)
    data["baseline"]["checksum"] = "bad"
    path.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="replay changed"):
        driver.run(out.name, True)
    assert driver.read(path) == data


def test_changed_source_stops_before_g(driver, experiment):
    out, original = experiment
    original["L6-F001"]["baseline"]["checksum"] = "bad"
    with pytest.raises(ValueError, match="06.4 trajectory"):
        driver.run(out.name, False)
    assert driver.read(out / "failure.json")["completed"] == 0
    assert not list(out.glob("G-*.json"))
    assert not (out / "run.json").exists()


@pytest.mark.parametrize("field", ["episode_id", "layout_hash", "seed"])
def test_rejects_overlapping_panels(driver, monkeypatch, field):
    f = dict(episode_id="f", layout_hash="old", seed=42)
    g = dict(episode_id="g", layout_hash="new", seed=51)
    g[field] = f[field]
    monkeypatch.setattr(driver.prior, "load_panel", lambda: {"f": f})
    monkeypatch.setattr(driver.fresh, "load_panel", lambda: {"g": g})
    with pytest.raises(ValueError, match="overlapping"):
        driver.panels()
