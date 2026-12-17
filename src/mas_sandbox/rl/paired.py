"""Describe candidate team scores and paired differences across evaluation seeds."""

import statistics

from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.runner.experiment import paired_stats


def summarize(baseline: list[int], candidate: list[int], scale: int = 1) -> dict[str, object]:
    """Summarize aligned nonempty scores, with candidate minus baseline differences.

    mean, median and std describe candidate scores. std is the sample standard
    deviation, or None for a single seed. ci95 is the percentile bootstrap interval
    of the mean paired difference, using 5,000 draws, seed 42 and nearest ranks.
    A singleton interval is degenerate and cannot establish generalization.
    """
    # Inputs may be sums over training seeds. Divide after pairing to avoid rounding.
    if type(scale) is not int or scale < 1:
        raise ValueError("scale must be a positive integer")
    if not baseline or len(baseline) != len(candidate):
        raise ValueError("Expected equally sized, nonempty paired scores")
    if any(type(value) is not int for value in baseline + candidate):
        raise TypeError("Scores must be integers")
    pairs = list(zip(baseline, candidate, strict=True))
    stats = paired_stats(pairs)
    assert stats.mean_b is not None and stats.mean_diff is not None
    differences = [b - a for a, b in pairs]
    rng = DeterministicRng(42)
    draws = sorted(
        statistics.fmean(rng.choice(differences) for _ in differences) for _ in range(5000)
    )
    return {
        "mean": stats.mean_b / scale,
        "median": statistics.median(candidate) / scale,
        "std": statistics.stdev(candidate) / scale if len(candidate) > 1 else None,
        "wins": stats.b_greater,
        "ties": stats.ties,
        "losses": stats.b_less,
        "delta": stats.mean_diff / scale,
        "ci95": [draws[124] / scale, draws[4874] / scale],
    }
