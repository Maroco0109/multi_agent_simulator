"""Model-independent RLOO reward arithmetic and masked categorical sampling."""

import math
from collections.abc import Sequence

from mas_sandbox.policies.llm_scores import score

GROUP_SIZE = 4


def advantages(rewards: Sequence[int]) -> tuple[float, ...]:
    """Each trajectory's reward minus the mean of the other three rewards."""
    if len(rewards) != GROUP_SIZE or any(type(r) is not int or r not in (0, 1) for r in rewards):
        raise ValueError("expected four binary integer rewards")
    total = sum(rewards)
    return tuple(r - (total - r) / (GROUP_SIZE - 1) for r in rewards)


def objective(rewards: Sequence[int], log_probs: Sequence[Sequence[float]]) -> float:
    """Negative average advantage-weighted sum of the sampled action log probabilities."""
    weights = advantages(rewards)
    if len(log_probs) != GROUP_SIZE:
        raise ValueError("expected four trajectory probability sequences")
    terms = []
    try:
        for weight, trajectory in zip(weights, log_probs, strict=True):
            if any(not math.isfinite(p) or p > 0 for p in trajectory):
                raise ValueError("invalid sampled log probability")
            if weight:
                terms.append(-weight * math.fsum(trajectory) / GROUP_SIZE)
        result = math.fsum(terms)
    except OverflowError as error:
        raise ValueError("nonfinite objective") from error
    if not math.isfinite(result):
        raise ValueError("nonfinite objective")
    return result


def sample(
    logits: Sequence[float], labels: tuple[int, ...], draw: float
) -> tuple[int, float, tuple[float, ...]]:
    """Draw one allowed label using an explicit uniform variate and canonical label order."""
    if not math.isfinite(draw) or not 0 <= draw < 1:
        raise ValueError("draw must be in [0, 1)")
    probabilities = score(logits, labels).probabilities
    positive_labels = [i for i, p in enumerate(probabilities) if p > 0]
    # Guard the final bucket against cumulative rounding at the upper boundary.
    label = positive_labels[-1]
    cumulative = 0.0
    for candidate in positive_labels:
        cumulative += probabilities[candidate]
        if draw < cumulative:
            label = candidate
            break
    return label, math.log(probabilities[label]), probabilities
