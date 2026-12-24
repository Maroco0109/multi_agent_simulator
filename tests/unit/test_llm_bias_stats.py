"""Complete factorial synthetic cases isolate compass, digit and menu preferences."""

from copy import deepcopy
from itertools import product

import pytest


@pytest.fixture
def summarize(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    from llm_bias_stats import summarize

    return summarize


def case(preference, episode="layout-1", tick=1, labels=(0, 1, 2, 3)):
    cells = []
    for rotation, shift, order in product(range(4), range(4), range(len(labels))):
        allowed = tuple((d + rotation + shift) % 4 for d in labels)
        target = {
            "digit": 1,
            "compass": (1 + shift) % 4,
            "physical": allowed[0],
            "first": allowed[order],
            "uniform": None,
        }[preference]
        if target in allowed:
            probabilities = [float(i == target) for i in range(4)]
        else:
            probabilities = [1 / len(labels) if i in allowed else 0 for i in range(4)]
        cells.append(dict(rotation=rotation, shift=shift, order=order, probabilities=probabilities))
    return dict(episode_id=episode, branch=0, tick=tick, labels=list(labels), cells=cells)


@pytest.mark.parametrize(
    ("preference", "digit", "east", "menu", "tv"),
    [
        ("digit", 75, 0, 0, {"shift": 100, "rotation": 100, "order": 0}),
        ("compass", 0, 75, 0, {"shift": 0, "rotation": 100, "order": 0}),
        ("physical", 0, 0, 0, {"shift": 0, "rotation": 0, "order": 0}),
        ("first", 0, 0, 75, {"shift": 0, "rotation": 0, "order": 100}),
        ("uniform", 0, 0, 0, {"shift": 0, "rotation": 0, "order": 0}),
    ],
)
def test_identifies_distinct_preferences(summarize, preference, digit, east, menu, tv):
    result = summarize([case(preference)])
    for name, expected in (("digit_1", digit), ("east", east), ("digit_minus_east", digit - east)):
        assert result["primary"][name] == dict(
            estimate_pp=expected, lower_pp=expected, upper_pp=expected
        )
    assert result["menu_first_excess_pp"] == menu
    assert result["aligned_tv_pp"] == tv
    assert result["fixed_digit_rotation_tv_pp"] == (100 if preference == "compass" else 0)
    assert result["cases"] == result["layouts"] == 1
    assert result["cells"] == 64


@pytest.mark.parametrize("k", [2, 3])
def test_conditions_on_legality(summarize, k):
    result = summarize([case("digit", labels=tuple(range(k)))])
    assert result["primary"]["digit_1"]["estimate_pp"] == pytest.approx(100 * (1 - 1 / k))
    assert result["primary"]["east"]["estimate_pp"] == pytest.approx(0)


def test_layout_equal_weight_and_paired_bootstrap(summarize):
    cases = [case("digit", tick=i + 1) for i in range(3)]
    cases.append(case("compass", episode="layout-2"))
    result = summarize(cases)
    assert result["layouts"] == 2
    assert result["cases"] == 4
    assert result["primary"]["digit_1"] == dict(estimate_pp=37.5, lower_pp=0, upper_pp=75)
    assert result["primary"]["east"] == dict(estimate_pp=37.5, lower_pp=0, upper_pp=75)
    assert result["primary"]["digit_minus_east"] == dict(estimate_pp=0, lower_pp=-75, upper_pp=75)
    assert summarize(list(reversed(cases))) == result


@pytest.mark.parametrize(
    "mutation",
    [
        lambda c: c["cells"].pop(),
        lambda c: c["cells"].append(deepcopy(c["cells"][0])),
        lambda c: c["cells"][0].update(rotation=True),
        lambda c: c["cells"][0].update(probabilities=[0.1, 0.1, 0.1, 0.7]),
        lambda c: c["cells"][0].update(probabilities=[float("nan"), 0, 0, 0]),
        lambda c: c["cells"][0].update(probabilities=[0.3, 0.3, 0, 0]),
        lambda c: c.update(labels=[1, 0]),
        lambda c: c.update(tick=-1),
        lambda c: c.update(branch=True),
    ],
    ids=[
        "missing",
        "duplicate",
        "bad-rotation",
        "mask",
        "nonfinite",
        "mass",
        "labels",
        "tick",
        "branch",
    ],
)
def test_rejects_invalid_case(summarize, mutation):
    observation = case("uniform", labels=(0, 1))
    mutation(observation)
    with pytest.raises(ValueError):
        summarize([observation])


def test_rejects_duplicate_or_empty_observations(summarize):
    observation = case("physical")
    with pytest.raises(ValueError, match="duplicate"):
        summarize([observation, deepcopy(observation)])
    with pytest.raises(ValueError, match="no eligible"):
        summarize([])
