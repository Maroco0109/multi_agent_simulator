import io
import json

import pytest


@pytest.fixture
def pilot(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import si_pilot

    monkeypatch.setattr(si_pilot, "resources", lambda: dict(pressure=1, swap_mib=12))
    return si_pilot


def test_memory_cutoff_uses_delta(pilot):
    initial = pilot.resources()
    pilot.guard(dict(pressure=1, swap_mib=1035), initial)
    for sample in (dict(pressure=2, swap_mib=12), dict(pressure=1, swap_mib=1036)):
        with pytest.raises(RuntimeError):
            pilot.guard(sample, initial)


def test_stop_on_three_errors_and_always_unload(pilot, monkeypatch):
    calls = []

    def fail(*args):
        raise pilot.ollama.ModelError("TIMEOUT")

    monkeypatch.setattr(pilot.ollama, "generate", fail)
    monkeypatch.setattr(pilot, "cli", lambda *args: calls.append(args) or "NAME")
    log = io.StringIO()
    rows = pilot.measure("test", ["prompt"] * 10, ("choice",), pilot.resources(), log)
    assert calls == [("ps",), ("stop", "test")]
    assert len(rows) == 3 and not pilot.summarize(rows, pilot.resources())["passed"]
    assert rows == list(map(json.loads, log.getvalue().splitlines()))


def test_one_error_allowed_only_if_all_diagnostics_attempted(pilot, monkeypatch):
    prompts = list(map(str, range(10)))

    def generate(model, prompt, *args):
        if prompt == "0":
            raise pilot.ollama.ModelError("INVALID_CHOICE")
        return "choice", 77, 4

    monkeypatch.setattr(pilot.ollama, "generate", generate)
    monkeypatch.setattr(pilot, "cli", lambda *args: "NAME")
    rows = pilot.measure("test", prompts, ("choice",), pilot.resources(), io.StringIO())
    assert pilot.summarize(rows, pilot.resources())["passed"]
    assert not pilot.summarize(rows[1:], pilot.resources())["passed"]


def test_busy_model_is_not_stopped(pilot, monkeypatch):
    calls = []
    monkeypatch.setattr(pilot, "cli", lambda *args: calls.append(args) or "NAME\nbusy")
    with pytest.raises(RuntimeError, match="busy"):
        pilot.measure("test", [], (), pilot.resources(), io.StringIO())
    assert calls == [("ps",)]


def test_memory_warning_saves_last_request_and_unloads(pilot, monkeypatch):
    initial = pilot.resources()
    samples = iter([initial, dict(pressure=2, swap_mib=12)])
    stops = []
    monkeypatch.setattr(pilot, "resources", lambda: next(samples))
    monkeypatch.setattr(pilot, "cli", lambda *args: stops.append(args) or "NAME")
    monkeypatch.setattr(pilot.ollama, "generate", lambda *args: ("choice", 321, 9))
    log = io.StringIO()
    rows = pilot.measure("test", ["prompt"] * 10, ("choice",), initial, log)
    report = pilot.summarize(rows, initial)
    assert report["memory_stop"] and report["warm_median"] is None
    assert report["requests"] == 1 and not report["passed"]
    assert json.loads(log.getvalue())["pressure"] == 2
    assert stops[-1] == ("stop", "test")
