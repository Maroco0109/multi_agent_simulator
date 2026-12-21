import json
from pathlib import Path

import pytest

from mas_sandbox.rl.evolution import Result


def test_replay_detects_changed_version_and_missing_record(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import si_audit

    root = Path("runs/adv07")
    if not root.exists():
        pytest.skip("Local ADV-07 artifacts unavailable")
    records = [json.loads(line) for line in (root / "history.jsonl").read_text().splitlines()]
    frozen = json.loads((root / "frozen.json").read_text())
    measured = {}
    for r in records:
        for genes, cases, key in (
            (r["parent"], si_audit.training(r["seed"]), "summary"),
            (r["parent"], si_audit.GATE, "before"),
            (r["candidate"], si_audit.GATE, "after"),
        ):
            measured[tuple(genes), cases] = [Result(**r[key])]

    def measure(g, c):
        return measured[tuple(g), c]

    assert si_audit.replay(records, frozen, measure)["candidates"] == 30
    with pytest.raises(ValueError, match="coverage"):
        si_audit.replay(records[:-1], frozen, measure)
    records[0]["version"] = 1
    with pytest.raises(ValueError, match="version"):
        si_audit.replay(records, frozen, measure)
