"""Rebuild CO-07 solely from the published CSV, profile and frozen manifest."""

import argparse
import csv
import json
from pathlib import Path

from cooperation_final import checksum, locked_inputs
from cooperation_pilot import FREEZE, ROOT

from mas_sandbox.telemetry import cooperation_report

PUBLIC = ROOT / "docs/experiments"
TEXT = {
    "episode",
    "terrain",
    "group",
    "layout_hash",
    "scheduled_seat",
    "reason",
    "failure_stage",
    "checksum",
}
OPTIONAL = {"reassignment_delay", "recovery_success", "delivery_rate"}


def parse_row(raw):
    row = {}
    for key, value in raw.items():
        if key in TEXT:
            row[key] = value
        elif not value and key in OPTIONAL:
            row[key] = None
        elif key.endswith("_rate"):
            row[key] = float(value)
        else:
            row[key] = int(value)
    if row["success"] != int(row["reason"] == "DELIVERED"):
        raise ValueError("termination and outcome disagree")
    if (
        row["sent"] + row["rejected"] != row["proposed"]
        or row["received"] > row["eligible_deliveries"]
    ):
        raise ValueError("communication counts disagree")
    if row["departure_injected"] and not row["scheduled_seat"]:
        raise ValueError("unscheduled departure")
    if row["reassignment_delay"] is not None and row["recovery_success"] is None:
        raise ValueError("missing recovery denominator")
    return row


def rebuild(episodes, profile):
    _, batch = locked_inputs()
    metadata = json.loads(profile.read_text())
    sources = {
        "freeze_sha256": checksum(FREEZE),
        "runner_sha256": checksum(ROOT / "scripts/cooperation_final.py"),
        "csv_sha256": checksum(episodes),
    }
    if metadata["split"] != "evaluation" or any(metadata[k] != v for k, v in sources.items()):
        raise ValueError("evaluation files or code changed")
    with episodes.open(newline="", encoding="utf-8") as stream:
        rows = [parse_row(row) for row in csv.DictReader(stream)]
    if metadata["episodes"] != len(rows) or any(
        sum(r[k] for r in rows) != metadata[k] for k in ("ticks", "decisions", "log_bytes")
    ):
        raise ValueError("profile totals disagree")
    result = cooperation_report.summary(batch, rows)
    result["sources"] = {
        **sources,
        "report_sha256": checksum(Path(cooperation_report.__file__)),
        "cli_sha256": checksum(Path(__file__)),
    }
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--episodes", type=Path, default=PUBLIC / "42-co07-episodes.csv")
    parser.add_argument("--profile", type=Path, default=PUBLIC / "42-co07-profile.json")
    parser.add_argument("--check", action="store_true", help="compare with published report")
    args = parser.parse_args()
    result = rebuild(args.episodes, args.profile)
    text = json.dumps(result, sort_keys=True, indent=2, allow_nan=False) + "\n"
    if args.check:
        if text != (PUBLIC / "42-co07-summary.json").read_text():
            raise SystemExit("CO-07 mismatch")
        print("CO-07 verified:", result["primary"])
    else:
        print(text, end="")


if __name__ == "__main__":
    main()
