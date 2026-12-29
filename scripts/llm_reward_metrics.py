"""LLM-06.7 paired distance rankings within sibling branches."""

from collections import Counter
from itertools import product
from statistics import fmean

from cooperation_pilot import percentile
from llm_carry_stats import STRATA

from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.runner.cooperation_study import TERRAINS

BOOTSTRAP_SEED = 42
BOOTSTRAP_DRAWS = 5_000
PROXIES = ("manhattan", "bfs")
DIFFERENCE = "bfs_minus_manhattan"
TALLY = (
    "concordant",
    "tied",
    "reversed",
    "strict_counterexample_families",
    "top_tie_families",
)


def _mean(values):
    return fmean(values) if values else None


def _score(successes, failures, proxy):
    outcomes = Counter(
        "concordant"
        if first[proxy] > second[proxy]
        else "tied"
        if first[proxy] == second[proxy]
        else "reversed"
        for first, second in product(successes, failures)
    )
    best_success = max(record[proxy] for record in successes)
    best_failure = max(record[proxy] for record in failures)
    return dict(
        concordant=outcomes["concordant"],
        tied=outcomes["tied"],
        reversed=outcomes["reversed"],
        strict_counterexample_families=int(best_failure > best_success),
        top_tie_families=int(best_failure == best_success),
        rate=(outcomes["concordant"] + 0.5 * outcomes["tied"]) / (len(successes) * len(failures)),
    )


def _family(records):
    if not isinstance(records, list):
        raise ValueError("expected a list of sibling branches")
    live = {0: [], 1: []}
    terminal = 0
    for record in records:
        if not isinstance(record, dict):
            raise ValueError("expected a branch record")
        reward = record.get("reward")
        if type(reward) is not int or reward not in (0, 1):
            raise ValueError("invalid final delivery reward")
        if type(record.get("terminal")) is not bool or any(
            type(record.get(proxy)) is not int for proxy in PROXIES
        ):
            raise ValueError("invalid distance measurement")
        if record["terminal"]:
            terminal += 1
        else:
            live[reward].append(record)
    pairs = len(live[0]) * len(live[1])
    metrics = {proxy: _score(live[1], live[0], proxy) for proxy in PROXIES} if pairs else {}
    return dict(terminal_branches=terminal, discordant_pairs=pairs, metrics=metrics)


def _layout(layout):
    families = [_family(records) for records in layout["families"]]
    eligible = [family for family in families if family["discordant_pairs"]]
    metrics = {}
    for proxy in PROXIES:
        scores = [family["metrics"][proxy] for family in eligible]
        tally = {field: sum(score[field] for score in scores) for field in TALLY}
        metrics[proxy] = tally | dict(
            rate=_mean([score["rate"] for score in scores]),
            strict_counterexample_layouts=int(tally["strict_counterexample_families"] > 0),
        )
    metrics[DIFFERENCE] = dict(
        rate=metrics["bfs"]["rate"] - metrics["manhattan"]["rate"] if eligible else None
    )
    return dict(
        terrain=layout["terrain"],
        seat=layout["seat"],
        families=len(families),
        eligible_families=len(eligible),
        terminal_branches=sum(family["terminal_branches"] for family in families),
        discordant_pairs=sum(family["discordant_pairs"] for family in eligible),
        metrics=metrics,
    )


def _bootstrap(scores):
    """Use one stream of eligible-layout resamples for both scores and their paired difference."""
    keys = (*PROXIES, DIFFERENCE)
    draws = {key: [] for key in keys}
    if scores:
        rng = DeterministicRng(BOOTSTRAP_SEED)
        for _ in range(BOOTSTRAP_DRAWS):
            sample = [rng.choice(scores) for _ in scores]
            for key in keys:
                draws[key].append(fmean(row[key] for row in sample))
    return draws


def _estimate(values, draws):
    omitted = (
        [fmean(values[:index] + values[index + 1 :]) for index in range(len(values))]
        if len(values) > 1
        else []
    )
    return dict(
        rate=_mean(values),
        lower=percentile(draws, 0.025) if draws else None,
        upper=percentile(draws, 0.975) if draws else None,
        loo_min=min(omitted, default=None),
        loo_max=max(omitted, default=None),
    )


def summarize(layouts):
    """Rank success over failure among nonterminal siblings and weight eligible layouts equally.

    Each layout has an episode ID, terrain, seat and list of sibling families. A branch has a
    binary final reward, a terminal flag at the window end, and signed integer improvements in
    Manhattan and static shortest-path distance. A positive improvement is closer to the exit.
    """
    if not isinstance(layouts, list):
        raise ValueError("expected a list of layouts")
    by_id = {}
    for layout in layouts:
        if not isinstance(layout, dict):
            raise ValueError("expected a layout record")
        episode_id = layout.get("episode_id")
        if (
            not isinstance(episode_id, str)
            or not episode_id
            or (layout.get("terrain"), layout.get("seat")) not in STRATA
            or not isinstance(layout.get("families"), list)
        ):
            raise ValueError("invalid layout identity or families")
        if episode_id in by_id:
            raise ValueError("duplicate layout ID")
        by_id[episode_id] = layout
    per_layout = {episode_id: _layout(by_id[episode_id]) for episode_id in sorted(by_id)}
    eligible = [row for row in per_layout.values() if row["discordant_pairs"]]
    scores = [{key: value["rate"] for key, value in row["metrics"].items()} for row in eligible]
    draws = _bootstrap(scores)
    metrics = {
        key: _estimate([score[key] for score in scores], samples) for key, samples in draws.items()
    }
    for proxy in PROXIES:
        metrics[proxy].update(
            {
                field: sum(row["metrics"][proxy][field] for row in eligible)
                for field in (*TALLY, "strict_counterexample_layouts")
            }
        )

    per_terrain = {}
    for terrain in TERRAINS:
        terrain_rows = [row for row in eligible if row["terrain"] == terrain]
        per_terrain[terrain] = dict(
            layouts=sum(row["terrain"] == terrain for row in per_layout.values()),
            eligible_layouts=len(terrain_rows),
            rates={
                key: _mean([row["metrics"][key]["rate"] for row in terrain_rows]) for key in metrics
            },
        )

    return dict(
        layouts=len(per_layout),
        eligible_layouts=len(eligible),
        **{
            key: sum(row[key] for row in per_layout.values())
            for key in ("families", "eligible_families", "terminal_branches", "discordant_pairs")
        },
        metrics=metrics,
        per_terrain=per_terrain,
        per_layout=per_layout,
    )
