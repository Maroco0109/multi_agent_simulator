"""Candidate summaries preserve pairing and reproducible uncertainty estimates."""

import pytest

from mas_sandbox.rl.paired import summarize


def test_candidate_summary_and_pair_direction():
    result = summarize([0, 30, 20], [10, 20, 20])
    assert result["mean"] == pytest.approx(50 / 3)
    assert result["median"] == 20
    assert result["std"] == pytest.approx(5.7735026919)
    assert (result["wins"], result["ties"], result["losses"]) == (1, 1, 1)
    assert result["delta"] == 0
    assert result["ci95"] == [-10, 10]


def test_constant_gain_preserves_pairs():
    baseline = [0, 100, 1000]
    candidate = [10, 110, 1010]
    assert summarize(baseline, candidate)["ci95"] == [10, 10]
    assert summarize(candidate, baseline)["ci95"] == [-10, -10]
    assert baseline == [0, 100, 1000]
    assert candidate == [10, 110, 1010]


def test_singleton_has_no_sample_standard_deviation():
    result = summarize([20], [10])
    assert result["std"] is None
    assert result["delta"] == -10
    assert result["ci95"] == [-10, -10]


def test_bootstrap_repeatable():
    baseline, candidate = [10, 50, 40, 80], [30, 40, 10, 90]
    assert summarize(baseline, candidate) == summarize(baseline, candidate)


@pytest.mark.parametrize("baseline,candidate", [([], []), ([1], []), ([1], [1, 2])])
def test_rejects_missing_pairs(baseline, candidate):
    with pytest.raises(ValueError):
        summarize(baseline, candidate)


@pytest.mark.parametrize("value", [True, 1.5, "1"])
def test_rejects_noninteger_score(value):
    with pytest.raises(TypeError):
        summarize([1], [value])


def test_seed_totals_rescale_scores_but_not_win_counts():
    stats = summarize([12, 24], [15, 21], scale=3)
    reference = summarize([4, 8], [5, 7])
    assert stats.pop("std") == pytest.approx(reference.pop("std"))
    assert stats == reference
    assert summarize([0], [15], scale=3)["std"] is None
    with pytest.raises(ValueError):
        summarize([12], [15], scale=0)
