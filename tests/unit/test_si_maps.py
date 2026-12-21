from collections import Counter
from dataclasses import replace

import pytest

from mas_sandbox.rl import si_maps
from mas_sandbox.rl.evolution import config
from mas_sandbox.scenarios.resource_race import generate_world


def test_manifest_has_disjoint_planned_cases():
    rows = si_maps.manifest()
    assert rows == si_maps.manifest()
    assert len(rows) == len({r["seed"] for r in rows}) == len({r["digest"] for r in rows}) == 290
    assert Counter(r["group"] for r in rows) == {
        "pilot": 50,
        "train-11": 50,
        "train-22": 50,
        "train-33": 50,
        "gate": 30,
        "final": 60,
    }
    assert {s for s, _ in si_maps.PILOT} == {"", "_open", "_maze"}
    assert Counter(s for s, _ in si_maps.FINAL) == {"": 15, "_rooms": 15, "_loop": 15, "_fork": 15}
    assert [si_maps.training(s)[0][1] for s in si_maps.SEEDS] == [710000, 710100, 710200]
    with pytest.raises(ValueError):
        si_maps.training(42)


def test_collision_seed_cannot_hide_same_layout(monkeypatch):
    spec, state = generate_world(config(""), 42)
    assert si_maps.layout_digest(spec, state) == si_maps.layout_digest(
        replace(spec, collision_seed=99), state
    )
    monkeypatch.setattr(
        si_maps, "generate_world", lambda cfg, seed: (replace(spec, collision_seed=seed), state)
    )
    with pytest.raises(ValueError, match="Overlapping"):
        si_maps.manifest()


def test_duplicate_seed_is_rejected(monkeypatch):
    monkeypatch.setattr(si_maps, "GATE", (("_rooms", si_maps.PILOT[0][1]),))
    with pytest.raises(ValueError, match="Overlapping"):
        si_maps.manifest()
