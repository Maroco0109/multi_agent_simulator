"""Layout-weighted direction and digit diagnostics for fully crossed carry prompts."""

import math
from collections import defaultdict
from itertools import product
from statistics import fmean

from cooperation_pilot import percentile

from mas_sandbox.core.rng import DeterministicRng

DIGITS = range(4)
FACTORS = ("shift", "rotation", "order")
PRIMARY = ("digit_1", "east", "digit_minus_east")


def _cell_grid(case):
    labels = case["labels"]
    if (
        not 2 <= len(labels) <= 4
        or any(type(d) is not int or d not in DIGITS for d in labels)
        or list(labels) != sorted(set(labels))
    ):
        raise ValueError("invalid legal physical directions")
    expected = set(product(DIGITS, DIGITS, range(len(labels))))
    cells = {}
    for cell in case["cells"]:
        key = (cell["rotation"], cell["shift"], cell["order"])
        if any(type(i) is not int for i in key) or key not in expected or key in cells:
            raise ValueError("unexpected or duplicate cell")
        rotation, shift, _ = key
        allowed = {(d + rotation + shift) % 4 for d in labels}
        probs = cell["probabilities"]
        if (
            len(probs) != 4
            or any(
                type(p) not in (int, float) or not math.isfinite(p) or p < 0 or p > 1 for p in probs
            )
            or not math.isclose(math.fsum(probs), 1.0, rel_tol=0.0, abs_tol=1e-6)
            or any(p != 0 for i, p in enumerate(probs) if i not in allowed)
        ):
            raise ValueError("invalid probabilities or mask")
        cells[key] = probs
    if cells.keys() != expected:
        raise ValueError("incomplete transformation grid")
    return labels, cells


def _case_metrics(case):
    labels, cells = _cell_grid(case)
    digit_samples = defaultdict(list)
    compass_samples = defaultdict(list)
    menu_first = []
    tv = defaultdict(list)
    fixed_digit_rotation = []
    baseline = cells[(0, 0, 0)]
    for (rotation, shift, order), probs in cells.items():
        for direction in labels:
            displayed = (direction + rotation) % 4
            digit = (displayed + shift) % 4
            digit_samples[digit].append(probs[digit])
            compass_samples[displayed].append(probs[digit])
        menu_first.append(probs[(labels[order] + rotation + shift) % 4])
        # Compare only nonidentity interventions changing one factor at a time.
        changed_factors = (bool(shift), bool(rotation), bool(order))
        if sum(changed_factors) == 1:
            factor = FACTORS[changed_factors.index(True)]
            tv[factor].append(
                math.fsum(abs(probs[(d + rotation + shift) % 4] - baseline[d]) for d in labels) / 2
            )
        # Rotate the map while cancelling the digit shift and keeping menu slots fixed.
        if rotation and (rotation + shift) % 4 == 0 and not order:
            fixed_digit_rotation.append(math.fsum(abs(probs[d] - baseline[d]) for d in labels) / 2)
    uniform = 1 / len(labels)
    digit_excess = [fmean(digit_samples[i]) - uniform for i in DIGITS]
    direction_excess = [fmean(compass_samples[i]) - uniform for i in DIGITS]
    return dict(
        digit_excess=digit_excess,
        direction_excess=direction_excess,
        menu_first_excess=fmean(menu_first) - uniform,
        aligned_tv={factor: fmean(tv[factor]) for factor in FACTORS},
        fixed_digit_rotation=fmean(fixed_digit_rotation),
        primary=(
            digit_excess[1],
            direction_excess[1],
            digit_excess[1] - direction_excess[1],
        ),
    )


def _bootstrap(primary):
    rng = DeterministicRng(42)
    samples = [[] for _ in PRIMARY]
    for _ in range(5000):
        draw = [rng.choice(primary) for _ in primary]
        for i, values in enumerate(samples):
            values.append(100 * fmean(row[i] for row in draw))
    return {
        name: dict(
            estimate_pp=100 * fmean(row[i] for row in primary),
            lower_pp=percentile(samples[i], 0.025),
            upper_pp=percentile(samples[i], 0.975),
        )
        for i, name in enumerate(PRIMARY)
    }


def summarize(cases):
    """Average observations within each eligible layout, then average layouts equally.

    All excesses and TV distances are reported in percentage points. Primary intervals
    resample complete layout-level paired metric vectors rather than individual prompts.
    """
    by_layout = defaultdict(list)
    identities = set()
    total_cells = 0
    for case in cases:
        episode, branch, tick = case["episode_id"], case["branch"], case["tick"]
        identity = (episode, branch, tick)
        if (
            not isinstance(episode, str)
            or not episode
            or type(branch) is not int
            or branch not in DIGITS
            or type(tick) is not int
            or tick < 1
            or identity in identities
        ):
            raise ValueError("invalid or duplicate observation identity")
        identities.add(identity)
        metrics = _case_metrics(case)
        by_layout[episode].append(metrics)
        total_cells += len(case["cells"])
    if not by_layout:
        raise ValueError("no eligible layouts")
    layouts = [by_layout[episode] for episode in sorted(by_layout)]

    def weighted(select):
        return 100 * fmean(fmean(select(row) for row in layout) for layout in layouts)

    primary = [
        tuple(fmean(row["primary"][i] for row in rows) for i in range(3)) for rows in layouts
    ]
    return dict(
        cases=len(identities),
        layouts=len(layouts),
        cells=total_cells,
        digit_excess_pp=[weighted(lambda row, i=i: row["digit_excess"][i]) for i in DIGITS],
        direction_excess_pp=[weighted(lambda row, i=i: row["direction_excess"][i]) for i in DIGITS],
        menu_first_excess_pp=weighted(lambda row: row["menu_first_excess"]),
        aligned_tv_pp={
            factor: weighted(lambda row, factor=factor: row["aligned_tv"][factor])
            for factor in FACTORS
        },
        fixed_digit_rotation_tv_pp=weighted(lambda row: row["fixed_digit_rotation"]),
        primary=_bootstrap(primary),
    )
