"""CO-06 배치 격리, 지표 통계, 자원 한도와 표본 재현성."""

import csv
import json
from collections import Counter
from dataclasses import replace
from pathlib import Path

import pytest

from mas_sandbox.runner.cooperation_study import (
    DEV_SEEDS,
    TERRAINS,
    cases,
    layout_hash,
    layouts,
    primary_comparison,
    validate_results,
)
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import generate_world

ROOT = Path(__file__).resolve().parents[2]


@pytest.fixture
def pilot(monkeypatch):
    monkeypatch.syspath_prepend(str(ROOT / "scripts"))
    import cooperation_pilot

    return cooperation_pilot


def test_frozen_design_and_paired_estimator(pilot):
    config = CooperationConfig()
    dev = layouts(config)
    final = layouts(config, final=True)
    assert json.loads(json.dumps(pilot.freeze(config, dev, final))) == json.loads(
        pilot.FREEZE.read_text()
    )
    assert len(list(cases(dev))) == 48 and len(list(cases(final))) == 720
    assert len({x.layout_hash for x in (*dev, *final)}) == 64
    assert not set(DEV_SEEDS).intersection(x.seed for x in final)
    for terrain in TERRAINS:
        assert Counter(x.seat for x in final if x.terrain == terrain) == dict(A=5, B=5, C=5)
    # Synthetic binary outcomes only. The held-out policies are never invoked here.
    rows = [
        dict(
            episode=c.key,
            terrain=c.layout.terrain,
            seed=c.layout.seed,
            layout_hash=c.layout.layout_hash,
            group=c.group,
            scheduled_seat=c.layout.seat if c.dropout else "",
            success=int((c.group == "B") != c.dropout),
        )
        for c in cases(final)
    ]
    assert primary_comparison(final, rows) == dict(
        gain_pp=100, lower_pp=100, upper_pp=100, wins=60, ties=0, losses=0, met=True
    )
    with pytest.raises(ValueError, match="누락"):
        validate_results(final, rows[:-1] + [rows[0]])
    with pytest.raises(ValueError, match="배치"):
        validate_results(final, [dict(rows[0], layout_hash="other"), *rows[1:]])


def test_hash_excludes_seed_and_supply_order():
    spec, state = generate_world(CooperationConfig(), 42)
    assert layout_hash(spec, state) == layout_hash(
        replace(spec, seed=99), replace(state, supplies=state.supplies[::-1])
    )


def test_published_pilot_rows():
    with (ROOT / "docs/experiments/41-co06-episodes.csv").open() as stream:
        rows = list(csv.DictReader(stream))
    for r in rows:
        r["seed"] = int(r["seed"])
        assert r["eligible_deliveries"] == r["received"]
    dev = layouts(CooperationConfig())
    validate_results(dev, rows)
    with pytest.raises(ValueError, match="60"):
        primary_comparison(dev, rows)


@pytest.mark.parametrize(
    "change,seconds,size",
    [
        ({"pressure": 2}, 0, 0),
        ({"swap_mib": 1034}, 0, 0),
        ({"free_mib": 20479}, 0, 0),
        ({}, 1800, 0),
        ({}, 0, 2**31),
    ],
)
def test_pilot_resource_thresholds(pilot, change, seconds, size):
    initial = dict(pressure=1, swap_mib=10, free_mib=20480)
    pilot.guard(initial, initial, 0, 0)
    with pytest.raises(RuntimeError):
        pilot.guard(initial, initial | change, seconds, size)
