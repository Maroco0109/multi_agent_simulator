import math

import pytest

from mas_sandbox.policies.llm_scores import check_reload, score


def test_mask_excludes_highest_disallowed_logit():
    result = score([10000.0, 1.0, 2.0, 10000.0], (1, 2))
    expected = 1 / (1 + math.exp(-1))
    assert result.label == 2
    assert result.probabilities == pytest.approx((0, 1 - expected, expected, 0))
    assert result.probabilities[0] == result.probabilities[3] == 0.0
    assert math.fsum(result.probabilities) == pytest.approx(1.0)
    assert result.log_probability == pytest.approx(math.log(expected))


def test_stable_softmax_and_tie_order():
    result = score([1e300, 1e300, -1e300, 1e300], (3, 1, 0, 2))
    assert result.label == 0
    assert result.probabilities == pytest.approx((1 / 3, 1 / 3, 0, 1 / 3))
    assert result.log_probability == pytest.approx(-math.log(3))


def test_single_allowed_label():
    result = score([5.0, 1.0, 10.0, 100.0], (1,))
    assert result.label == 1
    assert result.probabilities == (0, 1, 0, 0)
    assert result.log_probability == 0.0


@pytest.mark.parametrize("labels", [(), (1, 1), (-1, 1), (4,), (True,), (1.0,)])
def test_invalid_mask(labels):
    with pytest.raises(ValueError, match="invalid allowed labels"):
        score((0.0, 1.0, 2.0, 3.0), labels)


@pytest.mark.parametrize(
    "logits",
    [
        (),
        (1.0, 2.0, 3.0),
        (1.0, 2.0, 3.0, 4.0, 5.0),
        (1.0, 2.0, 3.0, float("inf")),
        (1.0, 2.0, 3.0, float("-inf")),
        (1.0, 2.0, float("nan"), 4.0),
    ],
)
def test_invalid_logits_even_when_masked(logits):
    with pytest.raises(ValueError, match="four finite logits"):
        score(logits, (0, 1))


def test_reload_returns_all_logit_drift():
    assert check_reload((0, 2, 1, 0), (0, 2, 1, 0.0001), (0, 1)) == pytest.approx(0.0001)


def test_reload_rejects_large_drift_in_disallowed_label():
    with pytest.raises(ValueError, match="reloaded"):
        check_reload((0, 2, 1, 0), (0, 2, 1, 0.0011), (0, 1))


def test_reload_rejects_different_choice_with_small_drift():
    with pytest.raises(ValueError, match="reloaded"):
        check_reload((1, 1, 0, 0), (1, 1.0001, 0, 0), (0, 1))
