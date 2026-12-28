"""LLM-06.5: estimate one-tick timing policies from paired carry branches."""

import math
from collections import defaultdict
from statistics import fmean

from cooperation_pilot import percentile
from llm_carry_stats import LAYOUTS, STRATA
from llm_causal_stats import DIRECTIONS
from llm_causal_stats import summarize as summarize_causal

from mas_sandbox.core.rng import DeterministicRng

GATE_TV = 0.05
MIN_GAIN_PP = 2.0
BOOTSTRAP_SEED = 42
BOOTSTRAP_DRAWS = 5000
TOLERANCE = 1e-12
ORDINALS = ("first", "second", "third")


def probabilities(values, allowed):
    if (
        not isinstance(values, (tuple, list))
        or len(values) != len(DIRECTIONS)
        or not all(type(p) in (int, float) and 0 <= p <= 1 for p in values)
        or any(p != 0 for d, p in zip(DIRECTIONS, values, strict=True) if d not in allowed)
        or not math.isclose(math.fsum(values), 1.0, rel_tol=0, abs_tol=TOLERANCE)
    ):
        raise ValueError("invalid direction probabilities or mask")
    return dict(zip(DIRECTIONS, values, strict=True))


def gate_test(cycle, allowed):
    """Decide using the current observation's probabilities and menu only."""
    distribution = probabilities(cycle, allowed)
    uniform = 1 / len(allowed)
    tv = math.fsum(abs(distribution[direction] - uniform) for direction in allowed) / 2
    return tv, tv > GATE_TV or math.isclose(tv, GATE_TV, rel_tol=0, abs_tol=TOLERANCE)


def _state(state, ordinal):
    allowed = state["allowed"]
    raw = probabilities(state["raw"], allowed)
    cycle = probabilities(state["cycle"], allowed)
    tv, passes_gate = gate_test(state["cycle"], allowed)
    rewards = {branch["command"]: branch["reward"] for branch in state["branches"]}
    winners = [d for d in allowed if rewards[d] == 1]
    raw_argmax = max(allowed, key=raw.__getitem__)
    cycle_argmax = max(allowed, key=cycle.__getitem__)
    return dict(
        ordinal=ordinal,
        tick=state["tick"],
        original=state["original"],
        allowed=allowed,
        successes=winners,
        rewards=rewards,
        raw=raw,
        cycle=cycle,
        raw_expected=math.fsum(raw[d] for d in winners) if len(winners) < len(allowed) else 1.0,
        cycle_expected=math.fsum(cycle[d] for d in winners) if len(winners) < len(allowed) else 1.0,
        uniform_expected=len(winners) / len(allowed),
        raw_argmax=raw_argmax,
        raw_argmax_reward=rewards[raw_argmax],
        cycle_argmax=cycle_argmax,
        cycle_argmax_reward=rewards[cycle_argmax],
        mixed=0 < len(winners) < len(allowed),
        tv=tv,
        passes_gate=passes_gate,
    )


def _layout(group):
    baseline = group["baseline"]["reward"]
    states = [_state(state, i) for i, state in enumerate(group["states"], 1)]
    gate = next((state for state in states if state["passes_gate"]), None)
    first = states[0] if states else None
    policies = {"rule": baseline}
    for i, ordinal in enumerate(ORDINALS):
        policies[f"{ordinal}_cycle"] = states[i]["cycle_expected"] if i < len(states) else baseline
    for arm in ("raw", "uniform"):
        policies[f"first_{arm}"] = first[f"{arm}_expected"] if first else baseline
    policies["gate_cycle"] = gate["cycle_expected"] if gate else baseline

    change = policies["gate_cycle"] - policies["first_cycle"]
    return dict(
        terrain=group["terrain"],
        seat=group["seat"],
        states=states,
        policy_rewards=policies,
        gate_choice=gate["ordinal"] if gate else None,
        gate_tick=gate["tick"] if gate else None,
        gate_vs_first_pp=100 * change,
        delayed_effect_pp=100 * change if gate and gate["ordinal"] > 1 else 0.0,
        abstention_effect_pp=100 * change if first and not gate else 0.0,
        ceilings=dict(
            first_best_direction=max(baseline, max(first["rewards"].values()))
            if first
            else baseline,
            best_timing_cycle=max([baseline, *(s["cycle_expected"] for s in states)]),
            best_timing_direction=max([baseline, *(max(s["rewards"].values()) for s in states)]),
        ),
    )


def _samples(layouts):
    strata = defaultdict(list)
    for index, layout in enumerate(layouts):
        strata[layout["terrain"], layout["seat"]].append(index)
    rng = DeterministicRng(BOOTSTRAP_SEED)
    return [
        tuple(rng.choice(strata[key]) for key in STRATA for _ in strata[key])
        for _ in range(BOOTSTRAP_DRAWS)
    ]


def _paired(differences, samples):
    # A tolerance for numeric equality avoids counting floating-point noise as wins or losses.
    exact = [0.0 if abs(delta) <= TOLERANCE else delta for delta in differences]
    draws = [100 * fmean(exact[i] for i in sample) for sample in samples]
    return dict(
        gain_pp=100 * fmean(exact),
        lower_pp=percentile(draws, 0.025),
        upper_pp=percentile(draws, 0.975),
        wins=sum(delta > 0 for delta in exact),
        ties=exact.count(0.0),
        losses=sum(delta < 0 for delta in exact),
    )


def _passes(comparison):
    gain = comparison["gain_pp"]
    enough_gain = gain > MIN_GAIN_PP or math.isclose(
        gain, MIN_GAIN_PP, rel_tol=0, abs_tol=100 * TOLERANCE
    )
    return enough_gain and comparison["lower_pp"] > 0


def summarize(groups, panel):
    """Check the panel, estimate paired policy rewards, and apply the G-only decision rule."""
    if panel not in ("F", "G"):
        raise ValueError("expected F or G")
    if len(groups) != LAYOUTS or {group["episode_id"] for group in groups} != {
        f"L6-{panel}{i:03d}" for i in range(1, LAYOUTS + 1)
    }:
        raise ValueError(f"expected all {LAYOUTS} {panel} layouts")
    # The two panels use identical manifests and branch records except for the ID letter.
    causal = summarize_causal(
        [group | {"episode_id": f"L6-F{group['episode_id'][-3:]}"} for group in groups]
    )
    per_layout = {
        group["episode_id"]: _layout(group)
        for group in sorted(groups, key=lambda group: group["episode_id"])
    }
    layouts = list(per_layout.values())
    samples = _samples(layouts)
    policy_names = layouts[0]["policy_rewards"]
    rewards = {key: [layout["policy_rewards"][key] for layout in layouts] for key in policy_names}

    def differences(treatment, control):
        return [a - b for a, b in zip(rewards[treatment], rewards[control], strict=True)]

    against_rule = {
        key: _paired(differences(key, "rule"), samples) for key in policy_names if key != "rule"
    }
    gate_vs_first = _paired(differences("gate_cycle", "first_cycle"), samples)
    timing_supported = _passes(gate_vs_first)
    delayed = [layout for layout in layouts if layout["gate_choice"] in (2, 3)]
    stayed = [layout for layout in layouts if layout["states"] and layout["gate_choice"] is None]
    mixed = [
        state | {"episode_id": key, "gate_selected": layout["gate_choice"] == state["ordinal"]}
        for key, layout in per_layout.items()
        for state in layout["states"]
        if state["mixed"]
    ]
    return dict(
        panel=panel,
        layouts=causal["layouts"],
        no_choice_layouts=causal["no_choice_layouts"],
        states=causal["states"],
        branches=causal["branches"],
        state_outcomes=causal["state_outcomes"],
        mixed_layouts=causal["mixed_layouts"],
        mixed_states=mixed,
        mixed_by_ordinal={
            ordinal: sum(s["ordinal"] == i for s in mixed) for i, ordinal in enumerate(ORDINALS, 1)
        },
        gate=dict(
            threshold_tv=GATE_TV,
            selected={
                ordinal: sum(layout["gate_choice"] == i for layout in layouts)
                for i, ordinal in enumerate(ORDINALS, 1)
            },
            no_opportunity=causal["no_choice_layouts"],
            abstained_with_opportunities=len(stayed),
            mixed_selected=sum(s["gate_selected"] for s in mixed),
            mixed_selection_rate=fmean(s["gate_selected"] for s in mixed) if mixed else None,
        ),
        policies={key: 100 * fmean(values) for key, values in rewards.items()},
        against_rule=against_rule,
        gate_vs_first_cycle=gate_vs_first,
        ceilings={
            key: 100 * fmean(layout["ceilings"][key] for layout in layouts)
            for key in layouts[0]["ceilings"]
        },
        decomposition=dict(
            delayed_layouts=len(delayed),
            abstained_layouts=len(stayed),
            delayed_contribution_pp=math.fsum(layout["delayed_effect_pp"] for layout in delayed)
            / LAYOUTS,
            abstention_contribution_pp=math.fsum(
                layout["abstention_effect_pp"] for layout in stayed
            )
            / LAYOUTS,
        ),
        assessment=dict(
            timing_improves=timing_supported if panel == "G" else None,
            replaces_rule=timing_supported and _passes(against_rule["gate_cycle"])
            if panel == "G"
            else None,
        ),
        per_layout=per_layout,
    )
