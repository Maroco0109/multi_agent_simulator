"""Check the skip policy for the public pytest JUnit report."""

import sys
from pathlib import Path
from xml.etree import ElementTree

LOCAL_AUDIT = (
    "tests.unit.test_si_audit",
    "test_replay_detects_changed_version_and_missing_record",
    "Local ADV-07 artifacts unavailable",
)


def check_report(path: Path, *, has_artifacts: bool) -> None:
    cases = ElementTree.parse(path).findall(".//testcase")
    if not cases or any(
        c.find("failure") is not None or c.find("error") is not None for c in cases
    ):
        raise ValueError("Empty or failed pytest report")
    skipped = [
        (case.get("classname"), case.get("name"), skip.get("message"))
        for case in cases
        for skip in case.findall("skipped")
    ]
    if skipped and (has_artifacts or skipped != [LOCAL_AUDIT] or len(skipped) == len(cases)):
        raise ValueError(f"Unexpected pytest skips: {skipped}")


if __name__ == "__main__":
    check_report(Path(sys.argv[1]), has_artifacts=Path("runs/adv07").exists())
