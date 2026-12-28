"""Validate paired carry paths and integrate their conditional delivery probabilities."""

import math
from collections import Counter
from statistics import fmean

import llm_sequence_proxy as proxy
from llm_carry_stats import LAYOUTS, STRATA
from llm_causal_stats import DIRECTIONS, _trajectory
from llm_debias_policy import average
from llm_timing_stats import _paired, _passes, _samples, probabilities

from mas_sandbox.policies.llm_scores import score


def branches(tree):
    return tree["choice"]["branches"] if tree["choice"] else []


def paths(tree):
    yield tree
    for child in branches(tree):
        yield from paths(child)


def validate(tree, tick=None, depth=0):
    record, node = tree["outcome"], tree["choice"]
    _trajectory(record)
    if len(record["applied"]) != depth or depth > 2:
        raise ValueError("invalid intervention depth")
    if depth == 0 and node is not None:
        tick = node["tick"]
    window = record["window"]
    if tick is None:
        if window is not None:
            raise ValueError("unexpected window")
    elif (
        type(tick) is not int
        or tick < 1
        or record["ticks"] < tick
        or window is None
        or window["terminal"] is not (record["ticks"] <= tick + 1)
        or not 0 <= window["blocks"] <= 2
        or abs(window["progress"]) > 2
    ):
        raise ValueError("invalid common window")
    if node is None:
        return
    allowed = node["allowed"]
    if (
        depth >= 2
        or node["tick"] != tick + depth
        or record["ticks"] < node["tick"]
        or not node["fork"]
        or node["original"] not in tuple(DIRECTIONS)
        or len(allowed) < 2
        or allowed != [d for d in DIRECTIONS if d in allowed]
        or len(branches(tree)) != len(allowed)
    ):
        raise ValueError("invalid sequence menu or tick")
    labels = tuple(DIRECTIONS.index(d) for d in allowed)
    probabilities(node["cycle"], allowed)
    if (
        tuple(node["cycle"]) != average(node["logits"], labels)
        or tuple(node["raw"]) != score(node["logits"][0], labels).probabilities
    ):
        raise ValueError("direction probabilities changed")
    for command, child in zip(allowed, branches(tree), strict=True):
        result = child["outcome"]
        applied = result["applied"]
        if (
            len(applied) != depth + 1
            or applied[:-1] != record["applied"]
            or applied[-1]["command"] != command
            or applied[-1]["tick"] != node["tick"]
            or applied[-1]["fork"] != node["fork"]
            or type(applied[-1]["blocked"]) is not bool
            or (depth == 1 and result["window"]["blocks"] != sum(a["blocked"] for a in applied))
        ):
            raise ValueError("unpaired sequence branch")
        if command == node["original"] and result | {"applied": record["applied"]} != record:
            raise ValueError("original direction did not reproduce parent")
        validate(child, tick, depth + 1)


def expected(tree, horizon, mode):
    """At a missing second menu the recorded one-step return already includes rule continuation."""
    node = tree["choice"]
    if not horizon or node is None:
        return tree["outcome"]["reward"]
    weights = probabilities(node["cycle"], node["allowed"])
    return math.fsum(
        (weights[d] if mode == "cycle" else 1 / len(node["allowed"]))
        * expected(child, horizon - 1, mode)
        for d, child in zip(node["allowed"], branches(tree), strict=True)
    )


def layout(tree):
    validate(tree)
    one = branches(tree)
    two = [child for first in one for child in branches(first)]
    rule = tree["outcome"]["reward"]
    first_max = max([rule, *(b["outcome"]["reward"] for b in one)])
    both_max = max([first_max, *(b["outcome"]["reward"] for b in two)])
    return dict(
        episode_id=tree["episode_id"],
        terrain=tree["terrain"],
        seat=tree["seat"],
        first_paths=len(one),
        second_paths=len(two),
        second_menus=sum(bool(branches(b)) for b in one),
        new_rescue=both_max > first_max,
        first_ceiling=first_max,
        second_ceiling=both_max,
        rewards=dict(rule=rule)
        | {
            f"{label}_{mode}": expected(tree, horizon, mode)
            for label, horizon in (("one", 1), ("two", 2))
            for mode in ("cycle", "uniform")
        },
    )


def summarize(groups):
    if (
        len(groups) != LAYOUTS
        or {g["episode_id"] for g in groups} != {f"L6-H{i:03}" for i in range(1, LAYOUTS + 1)}
        or len({g["layout_hash"] for g in groups}) != LAYOUTS
        or len({g["version"] for g in groups}) != 1
        or Counter((g["terrain"], g["seat"]) for g in groups) != Counter({k: 2 for k in STRATA})
    ):
        raise ValueError("expected complete, balanced H panel with a single adapter")
    groups = sorted(groups, key=lambda g: g["episode_id"])
    rows = [layout(g) for g in groups]
    samples = _samples(rows)

    def compare(a, b):
        return _paired([r["rewards"][a] - r["rewards"][b] for r in rows], samples)

    effects = {k: compare(k, "rule") for k in rows[0]["rewards"] if k != "rule"}
    primary = compare("two_cycle", "one_cycle")
    diagnostics = proxy.summarize(
        [
            dict(
                episode_id=g["episode_id"],
                terrain=g["terrain"],
                seat=g["seat"],
                families=[[b["outcome"] for b in branches(a)] for a in branches(g) if branches(a)],
            )
            for g in groups
        ]
    )
    outcomes = [p["outcome"] for group in groups for p in paths(group)]
    return dict(
        layouts=len(rows),
        games=len(outcomes),
        no_choice=sum(not r["first_paths"] for r in rows),
        second_layouts=sum(bool(r["second_paths"]) for r in rows),
        **{k: sum(r[k] for r in rows) for k in ("first_paths", "second_paths", "second_menus")},
        policies={k: 100 * fmean(r["rewards"][k] for r in rows) for k in rows[0]["rewards"]},
        against_rule=effects,
        two_vs_one=primary,
        ceilings={k: 100 * fmean(r[k] for r in rows) for k in ("first_ceiling", "second_ceiling")},
        new_rescues=[r["episode_id"] for r in rows if r["new_rescue"]],
        reasons=dict(Counter(t["reason"] for t in outcomes)),
        mean_per_game={k: fmean(t[k] for t in outcomes) for k in ("ticks", "energy", "sent")},
        proxy=diagnostics,
        assessment=dict(
            sequence_improves=_passes(primary),
            replaces_rule=_passes(primary) and _passes(effects["two_cycle"]),
            progress_candidate=diagnostics["progress_candidate"],
        ),
        per_layout=rows,
    )
