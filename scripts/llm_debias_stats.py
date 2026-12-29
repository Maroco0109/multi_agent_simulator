"""Paired carry-policy comparisons on the same development layouts and draws."""

import math
from collections import Counter, defaultdict
from statistics import fmean

from llm_carry_stats import STRATA, _paired, summarize

ARMS = ("raw", "cycle", "letters", "uniform")
PAIRS = (("cycle", "raw"), ("letters", "raw"), ("cycle", "uniform"))
DIRECTIONS = "NESW"


def _validate_decision(decision):
    labels = decision["labels"]
    probs, draw, label, logp = (
        decision[key] for key in ("probabilities", "draw", "label", "log_probability")
    )
    if (
        not 2 <= len(labels) <= 4
        or any(type(d) is not int or not 0 <= d < 4 for d in labels)
        or list(labels) != sorted(set(labels))
        or type(label) is not int
        or label not in labels
        or decision["command"] != DIRECTIONS[label]
    ):
        raise ValueError("invalid physical action or mask")
    if (
        len(probs) != 4
        or any(type(p) not in (int, float) or not 0 <= p <= 1 for p in probs)
        or any(p != 0 for i, p in enumerate(probs) if i not in labels)
        or not math.isclose(math.fsum(probs), 1, abs_tol=1e-9, rel_tol=0)
        or probs[label] <= 0
        or type(logp) not in (int, float)
        or not math.isclose(logp, math.log(probs[label]), abs_tol=1e-6, rel_tol=0)
    ):
        raise ValueError("invalid physical action probabilities")
    # Allow rounding at an interval boundary when auditing the logged distribution.
    lower = math.fsum(probs[:label])
    if type(draw) not in (int, float) or not (
        0 <= draw < 1 and lower - 1e-12 <= draw <= lower + probs[label] + 1e-12
    ):
        raise ValueError("draw does not match the physical action")


def _first(branch):
    first = next(iter(branch["decisions"]), None)
    if first is None:
        if branch["fork"] is not None:
            raise ValueError("unexpected fork without a decision")
        return None
    if not branch["fork"]:
        raise ValueError("missing physical fork")
    return branch["fork"], first["tick"], first["labels"], first["original"]


def _tv(decision):
    uniform = 1 / len(decision["labels"])
    return math.fsum(abs(decision["probabilities"][d] - uniform) for d in decision["labels"]) * 50


def _mean(values):
    return fmean(values) if values else None


def _diagnostics(groups):
    decisions = [d for g in groups for b in g["branches"] for d in b["decisions"]]
    first_tv = {
        g["episode_id"]: _mean([_tv(b["decisions"][0]) for b in g["branches"] if b["decisions"]])
        for g in groups
    }
    return dict(
        mean_tv_from_uniform_pp=_mean([_tv(d) for d in decisions]),
        first_step_tv_from_uniform_pp=_mean([tv for tv in first_tv.values() if tv is not None]),
        first_step_tv_from_uniform_by_layout_pp=first_tv,
        mean_max_probability=_mean([max(d["probabilities"]) for d in decisions]),
        distinct_action_sequence_groups=sum(
            len({tuple((d["tick"], d["command"]) for d in b["decisions"]) for b in g["branches"]})
            > 1
            for g in groups
        ),
        action_counts=dict(Counter(d["command"] for d in decisions)),
    )


def _match(group, raw):
    for field in ("terrain", "seat", "layout_hash", "version", "baseline"):
        if group[field] != raw[field]:
            raise ValueError(f"unpaired {field}")
    raw_fork = _first(raw["branches"][0])
    for branch, reference in zip(group["branches"], raw["branches"], strict=True):
        if branch["seed"] != reference["seed"] or _first(branch) != raw_fork:
            raise ValueError("unpaired branch seed or first physical fork")
        if not branch["decisions"]:
            if branch["checksum"] != group["baseline"]["checksum"]:
                raise ValueError("no-choice replay differs from the rule baseline")
        elif branch["decisions"][0]["draw"] != reference["decisions"][0]["draw"]:
            raise ValueError("unpaired first action draw")
        for decision in branch["decisions"]:
            _validate_decision(decision)


def compare(panels):
    """Validate all four arms and bootstrap paired differences over layout strata."""
    if set(panels) != set(ARMS):
        raise ValueError("expected raw, cycle, letters and uniform arms")
    raw = {g["episode_id"]: g for g in panels["raw"]}
    arms = {}
    indexed = {}
    for arm in ARMS:
        groups = sorted(panels[arm], key=lambda g: g["episode_id"])
        stats = summarize(groups)
        current = {g["episode_id"]: g for g in groups}
        if current.keys() != raw.keys():
            raise ValueError("unpaired episode ID")
        for key, group in current.items():
            _match(group, raw[key])
        stats.update(_diagnostics(groups))
        arms[arm] = stats
        indexed[arm] = current

    paired = {}
    for treatment, control in PAIRS:
        strata = defaultdict(list)
        for key, group in indexed[treatment].items():
            difference = sum(b["reward"] for b in group["branches"]) - sum(
                b["reward"] for b in indexed[control][key]["branches"]
            )
            strata[group["terrain"], group["seat"]].append(difference)
        paired[f"{treatment}_vs_{control}"] = _paired([strata[key] for key in STRATA])
    return dict(arms=arms, paired=paired)
