"""LLM-06.1 paired development-panel diagnostics, without model or storage access."""

from collections import Counter, defaultdict
from statistics import fmean

from cooperation_pilot import percentile

from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.runner.cooperation_study import TERRAINS

K = 4
LAYOUTS = 24
STRATA = tuple((terrain, seat) for terrain in TERRAINS for seat in "ABC")
REASONS = ("DELIVERED", "INSUFFICIENT_AGENTS", "TIMEOUT")
DIRECTIONS = frozenset("NESW")
KINDS = ("no_choice", "tied", "mixed")


def _validate_trajectory(trajectory, branch):
    reward, reason = trajectory["reward"], trajectory["reason"]
    if (
        trajectory["branch"] != branch
        or type(reward) is not int
        or reward not in (0, 1)
        or reason not in REASONS
        or reward != int(reason == "DELIVERED")
    ):
        raise ValueError("invalid trajectory identity or reward")
    for field in ("ticks", "sent", "energy"):
        if type(trajectory[field]) is not int or trajectory[field] < 0:
            raise ValueError(f"invalid {field}")
    decisions = trajectory["decisions"]
    if branch == -1 and decisions:
        raise ValueError("baseline must not contain sampled decisions")
    ticks = [decision["tick"] for decision in decisions]
    if any(type(t) is not int or not 1 <= t <= trajectory["ticks"] for t in ticks):
        raise ValueError("invalid decision tick")
    if ticks != sorted(set(ticks)):
        raise ValueError("repeated or unordered decision tick")
    for decision in decisions:
        if (
            decision["command"] not in DIRECTIONS
            or type(decision["original"]) is not str
            or type(decision["moved"]) is not bool
            or type(decision["blocked"]) is not bool
            or (decision["moved"] and decision["blocked"])
        ):
            raise ValueError("invalid direction decision")


def _validate_group(group):
    baseline, branches = group["baseline"], group["branches"]
    _validate_trajectory(baseline, -1)
    if len(branches) != K:
        raise ValueError("expected four branches")
    for i, branch in enumerate(branches):
        _validate_trajectory(branch, i)
    if any(bool(b["decisions"]) != bool(branches[0]["decisions"]) for b in branches):
        raise ValueError("inconsistent first decision")
    rewards = {branch["reward"] for branch in branches}
    if not branches[0]["decisions"]:
        kind = "no_choice"
        if rewards != {baseline["reward"]}:
            raise ValueError("no-choice reward differs from baseline")
    else:
        if len({b["decisions"][0]["tick"] for b in branches}) != 1:
            raise ValueError("first decisions do not share a tick")
        kind = "mixed" if len(rewards) > 1 else "tied"
    if kind != group["kind"]:
        raise ValueError("incorrect group classification")


def _paired(strata):
    # Store integer quarter-reward differences for exact ties and deterministic draws.
    differences = [d for group in strata for d in group]
    rng = DeterministicRng(42)
    samples = [
        sum(rng.choice(group) for group in strata for _ in group) * 100 / (K * LAYOUTS)
        for _ in range(5000)
    ]
    return dict(
        gain_pp=sum(differences) * 100 / (K * LAYOUTS),
        lower_pp=percentile(samples, 0.025),
        upper_pp=percentile(samples, 0.975),
        wins=sum(d > 0 for d in differences),
        ties=sum(d == 0 for d in differences),
        losses=sum(d < 0 for d in differences),
    )


def _resources(trajectories):
    return dict(
        mean_sent=fmean(t["sent"] for t in trajectories),
        mean_energy=fmean(t["energy"] for t in trajectories),
        mean_ticks=fmean(t["ticks"] for t in trajectories),
        outcomes=dict(Counter(t["reason"] for t in trajectories)),
    )


def summarize(groups):
    """Validate and compare all 24 independent layouts, with four draws each."""
    if len(groups) != LAYOUTS or any(
        len({g[id_field] for g in groups}) != LAYOUTS for id_field in ("episode_id", "layout_hash")
    ):
        raise ValueError("expected 24 distinct episode IDs and layouts")
    strata = defaultdict(list)
    for group in sorted(groups, key=lambda g: g["episode_id"]):
        _validate_group(group)
        stratum = (group["terrain"], group["seat"])
        strata[stratum].append(
            sum(b["reward"] for b in group["branches"]) - K * group["baseline"]["reward"]
        )
    if set(strata) != set(STRATA) or any(len(values) != 2 for values in strata.values()):
        raise ValueError("expected two layouts per terrain and seat")

    baseline = [g["baseline"] for g in groups]
    branches = [b for g in groups for b in g["branches"]]
    decisions = [d for b in branches for d in b["decisions"]]
    counts = Counter(g["kind"] for g in groups)
    # First decisions share their history. Later decisions need not have comparable inputs.
    first = [[b["decisions"][0] for b in g["branches"]] for g in groups if g["kind"] != "no_choice"]
    return dict(
        layouts=len(groups),
        branches=len(branches),
        groups={kind: counts[kind] for kind in KINDS},
        baseline_delivered=sum(t["reward"] for t in baseline),
        delivered=sum(t["reward"] for t in branches),
        choices=len(decisions),
        changed=sum(d["command"] != d["original"] for d in decisions),
        moved=sum(d["moved"] for d in decisions),
        changed_and_moved=sum(d["moved"] and d["command"] != d["original"] for d in decisions),
        blocked=sum(d["blocked"] for d in decisions),
        differing_command_groups=sum(len({d["command"] for d in ds}) > 1 for ds in first),
        differing_moved_command_groups=sum(
            len({d["command"] for d in ds if d["moved"]}) > 1 for ds in first
        ),
        paired=_paired([strata[key] for key in STRATA]),
        baseline=_resources(baseline),
        experimental=_resources(branches),
    )
