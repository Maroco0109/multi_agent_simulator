from pathlib import Path

from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world
from mas_sandbox.telemetry.cooperation_metrics import episode_metrics
from mas_sandbox.telemetry.recorder import record_cooperation

MAP = Path(__file__).resolve().parents[2] / "configs/maps/cooperation_01.txt"


def test_recovery_and_delivery_denominator(tmp_path: Path) -> None:
    spec, initial = parse_world(MAP.read_text())
    run = record_cooperation(tmp_path / "e", spec, initial, CooperationConfig(), "E", {7: ("B",)})
    metrics = episode_metrics(run, initial, (7, "B"))
    assert metrics["success"] == 1
    assert metrics["ticks"] == 22
    assert metrics["departure_carrier"] == metrics["departure_assigned"] == 1
    assert metrics["reassignment_delay"] == 12
    assert metrics["recovery_success"] == 1
    assert metrics["eligible_deliveries"] == metrics["received"] == 22
    assert metrics["delivery_rate"] == 1.0
    assert metrics["cargo_moves"] == 3
    assert metrics["cargo_revisits"] == 0


def test_finished_before_departure_and_no_communication(tmp_path: Path) -> None:
    spec, initial = parse_world(MAP.read_text())
    run = record_cooperation(tmp_path / "a", spec, initial, CooperationConfig(), "A", {40: ("B",)})
    metrics = episode_metrics(run, initial, (40, "B"))
    assert metrics["departure_injected"] == 0
    assert metrics["recovery_success"] is None
    assert metrics["sent"] == 0
    assert metrics["delivery_rate"] is None
    assert metrics["duplicate_first_visits"] <= metrics["individual_first_visits"]


def test_immediate_termination_does_not_count_unperformed_receipts(tmp_path: Path) -> None:
    spec, initial = parse_world(MAP.read_text())
    run = record_cooperation(
        tmp_path / "e", spec, initial, CooperationConfig(), "E", {2: ("A", "B")}
    )
    metrics = episode_metrics(run, initial, (2, "A"))
    assert metrics["success"] == 0
    assert metrics["received"] == metrics["eligible_deliveries"] == 0
    assert metrics["rejected"] == 0
