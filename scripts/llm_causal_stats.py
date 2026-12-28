"""LLM-06.4 statistics for deterministic single-tick interventions."""

from collections import Counter, defaultdict
from fractions import Fraction
from statistics import fmean

from cooperation_pilot import percentile
from llm_carry_stats import LAYOUTS, REASONS, STRATA

from mas_sandbox.core.rng import DeterministicRng
from mas_sandbox.policies.llm_goal import INTERVAL, MAX_CHOICES

DIRECTIONS = "NESW"
OUTCOMES = ("all_failed", "all_delivered", "mixed")
LAYOUT_IDS = {f"L6-F{i:03d}" for i in range(1, LAYOUTS + 1)}


def _nonempty(value):
    return isinstance(value, str) and bool(value)


def _trajectory(record):
    reward, reason = record["reward"], record["reason"]
    if type(reward) is not int or reason not in REASONS or reward != int(reason == "DELIVERED"):
        raise ValueError("invalid trajectory reward or termination")
    for field, minimum in (("ticks", 1), ("sent", 0), ("energy", 0)):
        if type(record[field]) is not int or record[field] < minimum:
            raise ValueError(f"invalid trajectory {field}")
    if not _nonempty(record["checksum"]) or not isinstance(record["goals"], list):
        raise ValueError("invalid trajectory checksum or goals")


def _state(state, baseline, previous):
    tick = state["tick"]
    if type(tick) is not int or not 1 <= tick <= baseline["ticks"]:
        raise ValueError("invalid intervention tick")
    if previous is not None and tick - previous < INTERVAL:
        raise ValueError("intervention ticks are not ordered and sufficiently spaced")
    original, allowed, fork = state["original"], state["allowed"], state["fork"]
    if (
        original not in tuple(DIRECTIONS)
        or not isinstance(allowed, list)
        or not 2 <= len(allowed) <= 4
        or allowed != [d for d in DIRECTIONS if d in allowed]
        or not _nonempty(fork)
    ):
        raise ValueError("invalid intervention menu or fork")
    branches = state["branches"]
    if [branch["command"] for branch in branches] != allowed:
        raise ValueError("direction branches do not match the complete ordered menu")
    for branch in branches:
        _trajectory(branch)
        if (
            type(branch["tick"]) is not int
            or branch["tick"] != tick
            or branch["ticks"] < tick
            or branch["fork"] != fork
        ):
            raise ValueError("unpaired branch tick or fork")
        moved, blocked = branch["moved"], branch["blocked"]
        if type(moved) is not bool or type(blocked) is not bool or moved == blocked:
            raise ValueError("inconsistent physical move or block")
        if branch["command"] == original and any(
            branch[field] != baseline[field]
            for field in ("checksum", "reward", "reason", "ticks", "sent", "energy", "goals")
        ):
            raise ValueError("original direction did not reproduce baseline")
    return [b["reward"] for b in branches]


def _paired(strata):
    # At most three states of size 2, 3 or 4. A 72nd represents every
    # per-layout mean exactly, including ties and bootstrap inputs.
    scale = 72
    buckets = [[int(diff * scale) for diff in strata[key]] for key in STRATA]
    differences = [diff for bucket in buckets for diff in bucket]
    rng = DeterministicRng(42)
    factor = 100 / (LAYOUTS * scale)
    samples = [
        sum(rng.choice(bucket) for bucket in buckets for _ in bucket) * factor for _ in range(5000)
    ]
    return dict(
        gain_pp=sum(differences) * factor,
        lower_pp=percentile(samples, 0.025),
        upper_pp=percentile(samples, 0.975),
        wins=sum(diff > 0 for diff in differences),
        ties=sum(diff == 0 for diff in differences),
        losses=sum(diff < 0 for diff in differences),
    )


def _direction(branches):
    return dict(
        branches=len(branches),
        delivered=sum(b["reward"] for b in branches),
        moved=sum(b["moved"] for b in branches),
        blocked=sum(b["blocked"] for b in branches),
        outcomes={reason: sum(b["reason"] == reason for b in branches) for reason in REASONS},
        mean_energy=fmean(b["energy"] for b in branches) if branches else None,
        mean_sent=fmean(b["sent"] for b in branches) if branches else None,
        mean_ticks=fmean(b["ticks"] for b in branches) if branches else None,
    )


def summarize(groups):
    """Validate complete F records and compare rule vs. one uniform intervention."""
    if (
        len(groups) != LAYOUTS
        or {g["episode_id"] for g in groups} != LAYOUT_IDS
        or any(not _nonempty(g["layout_hash"]) for g in groups)
        or len({g["layout_hash"] for g in groups}) != LAYOUTS
    ):
        raise ValueError("expected 24 distinct F layout identities")
    if any(not _nonempty(g["version"]) for g in groups) or len({g["version"] for g in groups}) != 1:
        raise ValueError("expected one frozen policy version")

    strata = defaultdict(list)
    directions = {d: [] for d in DIRECTIONS}
    states = Counter()
    layouts = {}
    oracle = Fraction()
    for group in sorted(groups, key=lambda g: g["episode_id"]):
        baseline = group["baseline"]
        _trajectory(baseline)
        if len(group["states"]) > MAX_CHOICES:
            raise ValueError("too many intervention states")
        count = dict.fromkeys(OUTCOMES, 0)
        expected, best, previous = [], [], None
        for state in group["states"]:
            rewards = _state(state, baseline, previous)
            previous = state["tick"]
            upper, lower = max(rewards), min(rewards)
            outcome = "mixed" if upper != lower else "all_delivered" if upper else "all_failed"
            count[outcome] += 1
            for branch in state["branches"]:
                directions[branch["command"]].append(branch)
            expected.append(Fraction(sum(rewards), len(rewards)))
            best.append(upper)
        reward = baseline["reward"]
        # A non-intervention episode preserves its observed rule reward.
        uniform = sum(expected, Fraction()) / len(expected) if expected else Fraction(reward)
        upper = Fraction(sum(best), len(best)) if best else Fraction(reward)
        diff = uniform - reward
        strata[group["terrain"], group["seat"]].append(diff)
        states.update(count)
        oracle += upper - reward
        layouts[group["episode_id"]] = dict(
            baseline_reward=reward,
            state_outcomes=count,
            uniform_expected=float(uniform),
            uniform_gain_pp=float(100 * diff),
            oracle_upper_gain_pp=float(100 * (upper - reward)),
        )

    if set(strata) != set(STRATA) or any(len(values) != 2 for values in strata.values()):
        raise ValueError("expected two layouts per terrain and seat")
    mixed_layouts = sum(row["state_outcomes"]["mixed"] > 0 for row in layouts.values())
    no_choice = sum(not any(row["state_outcomes"].values()) for row in layouts.values())
    state_count = sum(states.values())
    return dict(
        layouts=LAYOUTS,
        branched_layouts=LAYOUTS - no_choice,
        no_choice_layouts=no_choice,
        mixed_layouts=mixed_layouts,
        mixed_layout_fraction=mixed_layouts / LAYOUTS,
        signal=mixed_layouts >= 3,
        states=state_count,
        mixed_state_fraction=states["mixed"] / state_count if state_count else None,
        state_outcomes={key: states[key] for key in OUTCOMES},
        branches=sum(map(len, directions.values())),
        baseline_delivered=sum(g["baseline"]["reward"] for g in groups),
        by_direction={key: _direction(values) for key, values in directions.items()},
        paired=_paired(strata),
        oracle_upper_gain_pp=float(100 * oracle / LAYOUTS),
        per_layout=layouts,
    )
