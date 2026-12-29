"""LLM-06.6: check whether intermediate metrics rank successful sibling branches higher."""

from itertools import product
from statistics import fmean

from cooperation_pilot import percentile
from llm_carry_stats import STRATA

from mas_sandbox.core.rng import DeterministicRng

BOOTSTRAP_SEED = 42
BOOTSTRAP_DRAWS = 5_000
MIN_LAYOUTS = 3
MIN_PROGRESS_RATE = 0.60
METRICS = {"progress": 1, "energy_used": -1, "blocks": -1}
OUTCOMES = ("concordant", "tied", "reversed")


def _window(trajectory):
    if not isinstance(trajectory, dict):
        raise ValueError("expected a trajectory with a final reward and window")
    reward, window = trajectory.get("reward"), trajectory.get("window")
    if type(reward) is not int or reward not in (0, 1):
        raise ValueError("invalid final delivery reward")
    if (
        not isinstance(window, dict)
        or type(window.get("terminal")) is not bool
        or any(type(window.get(metric)) is not int for metric in METRICS)
        or window["blocks"] < 0
    ):
        raise ValueError("invalid intermediate reward window")
    return reward, window


def _family(family):
    if not isinstance(family, list):
        raise ValueError("expected a list of sibling trajectories")
    by_reward = {0: [], 1: []}
    terminal_windows = 0
    for trajectory in family:
        reward, window = _window(trajectory)
        if window["terminal"]:
            terminal_windows += 1
        else:
            by_reward[reward].append(window)
    counts = {metric: dict.fromkeys(OUTCOMES, 0) for metric in METRICS}
    for success, failure in product(by_reward[1], by_reward[0]):
        for metric, direction in METRICS.items():
            difference = direction * (success[metric] - failure[metric])
            outcome = "concordant" if difference > 0 else "reversed" if difference < 0 else "tied"
            counts[metric][outcome] += 1
    return terminal_windows, len(by_reward[0]) * len(by_reward[1]), counts


def _layout(families):
    terminal_windows = discordant_pairs = eligible_families = 0
    counts = {metric: dict.fromkeys(OUTCOMES, 0) for metric in METRICS}
    family_rates = {metric: [] for metric in METRICS}
    for family in families:
        terminal, pairs, tally = _family(family)
        terminal_windows += terminal
        if not pairs:
            continue
        discordant_pairs += pairs
        eligible_families += 1
        for metric, outcomes in tally.items():
            for outcome in OUTCOMES:
                counts[metric][outcome] += outcomes[outcome]
            family_rates[metric].append((outcomes["concordant"] + 0.5 * outcomes["tied"]) / pairs)
    return dict(
        families=len(families),
        eligible_families=eligible_families,
        terminal_windows=terminal_windows,
        discordant_pairs=discordant_pairs,
        metrics={
            metric: counts[metric] | dict(rate=fmean(rates) if rates else None)
            for metric, rates in family_rates.items()
        },
    )


def _bootstrap(strata):
    buckets = [strata[key] for key in STRATA if strata[key]]
    rng = DeterministicRng(BOOTSTRAP_SEED)
    for _ in range(BOOTSTRAP_DRAWS):
        yield [rng.choice(bucket) for bucket in buckets for _ in bucket]


def summarize(layouts):
    """Count raw pairs and estimate rates with equal weight per eligible family and layout.

    Layouts have a unique episode ID, a terrain, a controlled seat and a list of sibling
    families. Compare only branches in the same family with different final rewards.
    Discard any branch whose measurement window reaches termination before forming pairs.
    """
    if not isinstance(layouts, list):
        raise ValueError("expected a list of layouts")
    by_id = {}
    for layout in layouts:
        if not isinstance(layout, dict):
            raise ValueError("invalid layout")
        episode_id, families = layout.get("episode_id"), layout.get("families")
        terrain, seat = layout.get("terrain"), layout.get("seat")
        if (
            not isinstance(episode_id, str)
            or not episode_id
            or not isinstance(families, list)
            or (terrain, seat) not in STRATA
        ):
            raise ValueError("invalid layout identity or families")
        if episode_id in by_id:
            raise ValueError("duplicate layout ID")
        by_id[episode_id] = layout

    strata = {key: [] for key in STRATA}
    per_layout = {}
    for episode_id, layout in sorted(by_id.items()):
        terrain, seat = layout["terrain"], layout["seat"]
        result = _layout(layout["families"])
        per_layout[episode_id] = dict(terrain=terrain, seat=seat) | result
        if result["discordant_pairs"]:
            strata[terrain, seat].append(result)
    eligible = [result for bucket in strata.values() for result in bucket]
    samples = list(_bootstrap(strata)) if eligible else []

    metrics = {}
    for metric in METRICS:
        counts = {
            outcome: sum(result["metrics"][metric][outcome] for result in eligible)
            for outcome in OUTCOMES
        }
        rate = fmean(result["metrics"][metric]["rate"] for result in eligible) if eligible else None
        draws = [
            fmean(result["metrics"][metric]["rate"] for result in sample) for sample in samples
        ]
        metrics[metric] = counts | dict(
            rate=rate,
            lower=percentile(draws, 0.025) if draws else None,
            upper=percentile(draws, 0.975) if draws else None,
        )

    progress = metrics["progress"]
    if not eligible:
        status = "no_discordant_pairs"
    elif len(eligible) < MIN_LAYOUTS:
        status = "insufficient_layouts"
    elif progress["rate"] >= MIN_PROGRESS_RATE and progress["lower"] > 0.50:
        status = "threshold_met"
    else:
        status = "below_threshold"

    return dict(
        layouts=len(per_layout),
        eligible_layouts=len(eligible),
        families=sum(result["families"] for result in per_layout.values()),
        eligible_families=sum(result["eligible_families"] for result in eligible),
        terminal_windows=sum(result["terminal_windows"] for result in per_layout.values()),
        discordant_pairs=sum(result["discordant_pairs"] for result in eligible),
        metrics=metrics,
        progress_candidate=status == "threshold_met",
        status=status,
        per_layout=per_layout,
    )
