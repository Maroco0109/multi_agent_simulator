import csv
from pathlib import Path

import pytest


def test_published_rehearsal_and_corruption(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import si_rollback

    with Path("docs/experiments/24-rounds.csv").open() as f:
        rows = [r for r in csv.DictReader(f) if (r["arm"], r["seed"]) == ("F", "11")]
    result = si_rollback.rehearse(rows)
    assert result["original_genes"] == (35, 3, 30, 0, 0)
    assert result["restored_genes"] == (35, 3, 25, 0, 0)
    assert result["restored_score"] == 4470
    assert result["versions"][-1]["score"] == 4520
    assert result["original_unchanged"]
    rows[0]["score_delta"] = "999"
    with pytest.raises(ValueError, match="mismatch"):
        si_rollback.rehearse(rows)
