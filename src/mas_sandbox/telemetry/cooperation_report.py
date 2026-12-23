"""CO-07 완전한 짝 평가의 결정론 요약."""

from collections import Counter
from statistics import median
from typing import Any

from mas_sandbox.runner.cooperation_study import (
    GROUPS,
    TERRAINS,
    Case,
    Layout,
    primary_comparison,
    validate_results,
)

TOTALS = (
    "sent",
    "received",
    "sent_bytes",
    "proposed",
    "rejected",
    "eligible_deliveries",
    "collision_agent_ticks",
    "exhausted_agents",
    "paired_ticks",
    "cargo_moves",
    "cargo_revisits",
    "stationary_carry_ticks",
    "individual_first_visits",
    "duplicate_first_visits",
    "departure_injected",
    "departure_carrier",
    "departure_assigned",
    "carry_ticks_A",
    "carry_ticks_B",
    "carry_ticks_C",
)


def aggregate(rows: list[dict[str, Any]]) -> dict[str, Any]:
    """비율은 합산 분모로 계산하고 미복구 사례도 담당자 이탈 분모에 포함한다."""
    totals = {k: sum(int(r[k]) for r in rows) for k in TOTALS}
    successes = sum(int(r["success"]) for r in rows)
    completed = [int(r["ticks"]) for r in rows if r["success"]]
    affected = [r for r in rows if r["recovery_success"] is not None]
    delays = [int(r["reassignment_delay"]) for r in affected if r["reassignment_delay"] is not None]
    return {
        "episodes": len(rows),
        "successes": successes,
        "success_rate": successes / len(rows) if rows else None,
        "successful_ticks_median": median(completed) if completed else None,
        "ticks": sum(int(r["ticks"]) for r in rows),
        "failures": dict(sorted(Counter(r["reason"] for r in rows if not r["success"]).items())),
        "failure_stages": dict(
            sorted(Counter(r["failure_stage"] for r in rows if not r["success"]).items())
        ),
        "totals": totals,
        "delivery_rate": totals["received"] / totals["eligible_deliveries"]
        if totals["eligible_deliveries"]
        else None,
        "rejection_rate": totals["rejected"] / totals["proposed"] if totals["proposed"] else None,
        "duplicate_exploration_rate": totals["duplicate_first_visits"]
        / totals["individual_first_visits"]
        if totals["individual_first_visits"]
        else None,
        "cargo_revisit_rate": totals["cargo_revisits"] / totals["cargo_moves"]
        if totals["cargo_moves"]
        else None,
        "recovery": {
            "affected": len(affected),
            "reassigned": len(delays),
            "without_reassignment": len(affected) - len(delays),
            "delivered_after_reassignment": sum(
                int(r["recovery_success"]) for r in affected if r["reassignment_delay"] is not None
            ),
            "delivery_successes": sum(int(r["recovery_success"]) for r in affected),
            "reassignment_ticks_median": median(delays) if delays else None,
        },
    }


def summary(batch: tuple[Layout, ...], rows: list[dict[str, Any]]) -> dict[str, Any]:
    """행은 CSV 숫자를 복원한 형식이어야 한다. 720판 완전성을 먼저 검사한다."""
    validate_results(batch, rows)
    if any(type(r["success"]) is not int or r["success"] not in (0, 1) for r in rows):
        raise ValueError("success must be binary integer")
    primary = primary_comparison(batch, rows)
    lookup = {r["episode"]: r for r in rows}
    comparisons = {}
    for dropout in (False, True):
        condition = "dropout" if dropout else "normal"
        for first, second in (("B", "A"), ("C", "B"), ("D", "C"), ("E", "D"), ("F", "E")):
            differences = [
                lookup[Case(layout, first, dropout).key]["success"]
                - lookup[Case(layout, second, dropout).key]["success"]
                for layout in batch
            ]
            comparisons[f"{condition}/{first}-{second}"] = {
                "pairs": len(differences),
                "wins": differences.count(1),
                "ties": differences.count(0),
                "losses": differences.count(-1),
                "gain_pp": sum(differences) * 100 / len(differences),
            }
    return {
        "schema_version": "cooperation.report.v1",
        "primary": primary,
        "overall": aggregate(rows),
        "condition": {
            condition: aggregate([r for r in rows if bool(r["scheduled_seat"]) == dropout])
            for dropout, condition in ((False, "normal"), (True, "dropout"))
        },
        "group_condition": {
            f"{condition}/{group}": aggregate(
                [r for r in rows if r["group"] == group and bool(r["scheduled_seat"]) == dropout]
            )
            for dropout, condition in ((False, "normal"), (True, "dropout"))
            for group in GROUPS
        },
        "terrain_condition": {
            f"{terrain}/{condition}/{group}": aggregate(
                [
                    r
                    for r in rows
                    if r["terrain"] == terrain
                    and r["group"] == group
                    and bool(r["scheduled_seat"]) == dropout
                ]
            )
            for terrain in TERRAINS
            for dropout, condition in ((False, "normal"), (True, "dropout"))
            for group in GROUPS
        },
        "paired_descriptive": comparisons,
    }
