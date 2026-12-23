"""통계와 분모는 합성 결과로만 검증한다."""

from copy import deepcopy

import pytest

from mas_sandbox.runner.cooperation_study import TERRAINS, Layout, cases
from mas_sandbox.telemetry.cooperation_report import TOTALS, aggregate, summary


def synthetic():
    batch = tuple(Layout(t, i, "ABC"[i % 3], f"{t}-{i}", ()) for t in TERRAINS for i in range(15))
    rows = []
    for c in cases(batch):
        success = int(c.group == "B" and not c.dropout)
        rows.append(
            dict(
                episode=c.key,
                terrain=c.layout.terrain,
                seed=c.layout.seed,
                layout_hash=c.layout.layout_hash,
                group=c.group,
                scheduled_seat=c.layout.seat if c.dropout else "",
                success=success,
                ticks=20 if success else 100,
                reason="DELIVERED" if success else "INSUFFICIENT_AGENTS",
                failure_stage="NONE" if success else "TRANSPORT",
                recovery_success=None,
                reassignment_delay=None,
                **dict.fromkeys(TOTALS, 0),
            )
        )
    return batch, rows


def test_paired_summary_and_input_order():
    batch, rows = synthetic()
    result = summary(batch, rows)
    assert result == summary(batch, rows[::-1])
    assert result["overall"]["successes"] == 60
    assert result["overall"]["episodes"] == 720
    assert result["primary"]["gain_pp"] == 100
    assert result["primary"]["met"]
    assert result["paired_descriptive"]["normal/C-B"] == dict(
        pairs=60, wins=0, ties=0, losses=60, gain_pp=-100
    )
    assert result["group_condition"]["normal/B"]["successful_ticks_median"] == 20
    assert all(r["episodes"] == 15 for r in result["terrain_condition"].values())


def test_weighted_delivery_and_recovery_denominators():
    _, rows = synthetic()
    a, b = deepcopy(rows[:2])
    a.update(received=2, eligible_deliveries=2, recovery_success=0, reassignment_delay=None)
    b.update(received=0, eligible_deliveries=8, recovery_success=1, reassignment_delay=12)
    result = aggregate([a, b])
    assert result["delivery_rate"] == 0.2
    assert result["recovery"] == dict(
        affected=2,
        reassigned=1,
        without_reassignment=1,
        delivered_after_reassignment=1,
        delivery_successes=1,
        reassignment_ticks_median=12,
    )
    assert aggregate([])["delivery_rate"] is None


def test_missing_duplicate_and_invalid_outcomes():
    batch, rows = synthetic()
    with pytest.raises(ValueError):
        summary(batch, rows[:-1])
    with pytest.raises(ValueError):
        summary(batch, rows[:-1] + [rows[0]])
    rows[0]["success"] = 0.5
    with pytest.raises(ValueError):
        summary(batch, rows)
