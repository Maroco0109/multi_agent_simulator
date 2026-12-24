import math

import pytest


@pytest.fixture
def rloo(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_rloo

    return llm_rloo


def test_advantages_leave_one_out_and_tied_rewards(rloo):
    assert rloo.advantages((1, 1, 0, 0)) == pytest.approx((2 / 3, 2 / 3, -2 / 3, -2 / 3))
    assert rloo.advantages((0, 1, 0, 0)) == pytest.approx((-1 / 3, 1, -1 / 3, -1 / 3))
    for reward in (0, 1):
        assert rloo.advantages((reward,) * 4) == (0.0,) * 4
        assert rloo.objective((reward,) * 4, ((-0.7,), (-0.1, -1.0), (), (-2.0,))) == 0


@pytest.mark.parametrize(
    "rewards", [(), (1, 0, 1), (0, 0, 0, 0, 1), (0, 1, 2, 0), (0, 1, True, 0), (1.0, 1, 0, 0)]
)
def test_invalid_rewards(rloo, rewards):
    with pytest.raises(ValueError):
        rloo.advantages(rewards)


def test_objective_sums_branch_actions_then_averages_four_rollouts(rloo):
    # A = [+1, -1/3, -1/3, -1/3]. The no-choice branch contributes zero.
    log_probs = ((-0.1, -0.2), (-0.6,), (), (-0.9, -1.2))
    assert rloo.objective((1, 0, 0, 0), log_probs) == pytest.approx((0.3 - 0.6 / 3 - 2.1 / 3) / 4)


@pytest.mark.parametrize("bad", [math.nan, math.inf, -math.inf, 0.01])
def test_invalid_log_probability_even_with_tied_advantage(rloo, bad):
    with pytest.raises(ValueError):
        rloo.objective((1, 1, 1, 1), ((bad,), (), (), ()))


def test_trajectory_count_must_match(rloo):
    with pytest.raises(ValueError):
        rloo.objective((1, 0, 0, 0), ((), (), ()))


def test_masked_sampler_keeps_canonical_order_and_duplicate_draws(rloo):
    logits = (1e10, 0.0, 0.0, 1e10)
    for draw, expected in ((0, 1), (0.49, 1), (0.5, 2), (math.nextafter(1.0, 0.0), 2)):
        label, logp, probs = rloo.sample(logits, (2, 1), draw)
        assert label == expected
        assert logp == pytest.approx(-math.log(2))
        assert probs == (0, 0.5, 0.5, 0)
        assert rloo.sample(logits, (1, 2), draw) == (label, logp, probs)


def test_sampler_extreme_logits_and_single_choice(rloo):
    assert rloo.sample((1e300, -1e300, 0, 0), (0, 1), 0) == (0, 0, (1, 0, 0, 0))
    assert rloo.sample((0, 1, 2, 3), (1,), math.nextafter(1.0, 0.0)) == (1, 0, (0, 1, 0, 0))
    label, logp, probs = rloo.sample((1000, 999, 998, 1001), (0, 1, 2), 0.9)
    assert label in (0, 1, 2)
    assert math.fsum(probs) == pytest.approx(1)
    assert logp == pytest.approx(math.log(probs[label]))
    assert probs[3] == 0


@pytest.mark.parametrize("draw", [-0.1, 1.0, math.nan, math.inf])
def test_invalid_draw(rloo, draw):
    with pytest.raises(ValueError):
        rloo.sample((0, 0, 0, 0), (0, 1), draw)


@pytest.mark.parametrize("labels", [(), (0, 0), (4,), (-1,), (True,)])
def test_illegal_mask(rloo, labels):
    with pytest.raises(ValueError):
        rloo.sample((0, 0, 0, 0), labels, 0.5)


def test_nonfinite_even_in_masked_logit_rejected(rloo):
    with pytest.raises(ValueError):
        rloo.sample((0, 0, math.nan, 0), (0, 1), 0.5)


def test_toy_objective_gradient_increases_success_probability(rloo):
    def loss(theta, rewards):
        # Four preselected trajectory actions, two duplicated successes and failures.
        _, _, probs = rloo.sample((theta, 0.0, 0.0, 0.0), (0, 1), 0)
        logs = [(math.log(probs[label]),) for label in (0, 0, 1, 1)]
        return rloo.objective(rewards, logs)

    theta = 0.0
    epsilon = 1e-5
    for rewards, expected_increase in (((1, 1, 0, 0), True), ((1, 1, 1, 1), False)):
        gradient = (loss(theta + epsilon, rewards) - loss(theta - epsilon, rewards)) / (2 * epsilon)
        updated = theta - 0.1 * gradient
        old = rloo.sample((theta, 0, 0, 0), (0, 1), 0)[2][0]
        new = rloo.sample((updated, 0, 0, 0), (0, 1), 0)[2][0]
        if expected_increase:
            assert gradient < 0 and new > old
        else:
            assert gradient == 0 and new == old
