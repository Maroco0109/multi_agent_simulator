"""Model-independent scoring for the four-label goal-selection policy."""

import math
from collections.abc import Sequence
from dataclasses import dataclass


@dataclass(frozen=True)
class Score:
    label: int
    probabilities: tuple[float, ...]
    log_probability: float


def score(logits: Sequence[float], labels: tuple[int, ...]) -> Score:
    """Normalize the allowed labels only and break greedy ties by label ID."""
    if len(logits) != 4 or not all(math.isfinite(value) for value in logits):
        raise ValueError("expected four finite logits")
    if (
        not labels
        or any(type(label) is not int or not 0 <= label < 4 for label in labels)
        or len(set(labels)) != len(labels)
    ):
        raise ValueError("invalid allowed labels")

    winner = min(labels, key=lambda label: (-logits[label], label))
    peak = logits[winner]
    weights = tuple(
        math.exp(logits[label] - peak) if label in labels else 0.0 for label in range(4)
    )
    denominator = math.fsum(weights)
    probabilities = tuple(weight / denominator for weight in weights)
    if not math.isclose(math.fsum(probabilities), 1.0, rel_tol=0.0, abs_tol=1e-12):
        raise ValueError("probability mass must sum to one")

    return Score(winner, probabilities, -math.log(denominator))


def check_reload(before: Sequence[float], after: Sequence[float], labels: tuple[int, ...]) -> float:
    """Require matching choices and at most 0.001 drift in all four logits."""
    before_score = score(before, labels)
    after_score = score(after, labels)
    drift = max(abs(left - right) for left, right in zip(before, after, strict=True))
    if drift > 0.001 or before_score.label != after_score.label:
        raise ValueError("reloaded logits or selected label changed")
    return drift
