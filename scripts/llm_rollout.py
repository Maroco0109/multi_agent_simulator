"""LLM-06: replay the same layout with independent categorical policy draws."""

import json
from collections import Counter
from dataclasses import asdict
from time import perf_counter

from llm_frozen import world
from llm_rloo import GROUP_SIZE as K
from llm_rloo import advantages, objective
from llm_sft import PILOT_SEED, TIMEOUT

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.core.rng import DeterministicRng, derive_seed
from mas_sandbox.policies.cooperation_motion import move
from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.policies.llm_prompt import GOALS
from mas_sandbox.runner.llm_goal import simulate
from mas_sandbox.telemetry.cooperation_log import digest, event


class TechnicalFailure(ValueError):
    """Discard the whole group after a fallback."""


def trace(frames, agent, seat, key, draws):
    """Audit information is constructed after the episode, never passed to the selector."""
    if any(o.fallback for o in agent.opportunities):
        raise TechnicalFailure(f"technical fallback: {[o.fallback for o in agent.opportunities]}")
    by_tick = {op.tick: (op, d) for op, d in zip(agent.opportunities, draws, strict=True)}
    visits = Counter()
    chain = digest((key, seat))
    fork = None
    paired = collections = loops = 0
    carried = set()
    first_pair = None
    supply_visible = False
    for tick, frame in enumerate(frames, 1):
        view = frame.views.get(seat)
        if view:
            visits[view.position] += 1
            supply_visible |= bool(view.supplies)
            command = frame.decisions[seat].command
            collections += int(command == "COLLECT")
            if view.partner:
                paired += 1
            if tick in by_tick:
                op, d = by_tick[tick]
                if fork is None:
                    # Previous transitions cover state, pending radio and visit history.
                    # Prepared views also include all seats' current inboxes and map memories.
                    fork = digest((chain, tick, {k: asdict(v) for k, v in frame.views.items()}))
                menu = agent._menu(view)
                alternatives = {
                    str(n): move(view, GOALS[n], menu[n], visits, agent.seed) for n in op.labels
                }
                if alternatives[str(d["label"])] != command:
                    raise ValueError("sampled goal was not executed")
                d.update(
                    tick=tick,
                    event=op.event,
                    executed=asdict(frame.decisions[seat]),
                    commands=alternatives,
                    received=[asdict(m) for m in view.inbox],
                )
        if frame.state.pair:
            first_pair = first_pair or tick
            position = frame.state.cargo
            loops += int(position in carried)
            carried.add(position)
        chain = event(frame, tick, key, chain)["checksum"]
    final = frames[-1].state
    if final.reason not in ("DELIVERED", "TIMEOUT", "INSUFFICIENT_AGENTS"):
        raise ValueError("unfinished trajectory")
    return dict(
        fork=fork,
        checksum=chain,
        reason=final.reason,
        reward=int(final.reason == "DELIVERED"),
        ticks=len(frames),
        paired_ticks=paired,
        first_pair=first_pair,
        supply_visible=supply_visible,
        collect_commands=collections,
        repeated_cargo_ticks=loops,
    )


def rollout(model, monitor, args, key, branch, seed=PILOT_SEED):
    rng = DeterministicRng(derive_seed(seed, key, branch))
    draws = []

    def select(prompt):
        monitor.sample()
        start = perf_counter()
        number = rng.randbelow(1 << 53) / 2**53
        result = model.draw(prompt, number)
        if perf_counter() - start > TIMEOUT:
            raise TimeoutError("inference over budget")
        draws.append(result)
        return Choice(result["label"], result["log_probability"])

    frames, agent = simulate(*args, select, count_tokens=model.count_tokens)
    info = trace(frames, agent, args[-1], key, draws)
    # Only the simulator fields need enum normalization; logits and scores are floats.
    for d in draws:
        for field in ("commands", "executed", "received"):
            d[field] = json.loads(canonical_json(d[field]))
    return dict(branch=branch, seed=rng.seed, decisions=draws, **info)


def classify(branches):
    if len(branches) != K or [b["branch"] for b in branches] != list(range(K)):
        raise ValueError("incomplete group")
    if len({b["seed"] for b in branches}) != K or len({b["fork"] for b in branches}) != 1:
        raise ValueError("incorrect branch seed or pre-decision state")
    if branches[0]["fork"] is None:
        if any(b["decisions"] for b in branches) or len({b["checksum"] for b in branches}) != 1:
            raise ValueError("inconsistent no-choice group")
        return "no_choice"
    if not all(b["decisions"] for b in branches):
        raise ValueError("missing choice")
    first = [b["decisions"][0] for b in branches]
    for field in ("tick", "prompt_hash", "tokens", "labels", "logits"):
        if any(d[field] != first[0][field] for d in first):
            raise ValueError(f"different initial {field}")
    return "mixed" if len({b["reward"] for b in branches}) > 1 else "tied"


def collect(model, monitor, config, panel, row, version, seed=PILOT_SEED):
    key = row["episode_id"]
    args = world(config, panel, row)
    branches = []
    for branch in range(K):
        monitor.sample()
        branches.append(rollout(model, monitor, args, key, branch, seed))
    kind = classify(branches)
    rewards = [b["reward"] for b in branches]
    logs = [[d["log_probability"] for d in b["decisions"]] for b in branches]
    return dict(
        episode_id=key,
        layout_hash=row["layout_hash"],
        seat=row["seat"],
        version=version,
        kind=kind,
        branches=branches,
        advantages=list(advantages(rewards)),
        loss=objective(rewards, logs),
    )


def diagnostics(groups):
    branches = [b for g in groups for b in g["branches"]]
    decisions = [d for b in branches for d in b["decisions"]]
    pairs = [d["commands"] for d in decisions if "1" in d["commands"] and "2" in d["commands"]]
    return dict(
        groups=dict(Counter(g["kind"] for g in groups)),
        branches=len(branches),
        choices=len(decisions),
        delivered=sum(b["reward"] for b in branches),
        labels=dict(Counter(str(d["label"]) for d in decisions)),
        first_label_varies=sum(
            len({b["decisions"][0]["label"] for b in g["branches"]}) > 1
            for g in groups
            if g["kind"] != "no_choice"
        ),
        gather_support_same=sum(p["1"] == p["2"] for p in pairs),
        gather_support_available=len(pairs),
        intervened_before_pair=sum(
            any(d["tick"] <= b["first_pair"] for d in b["decisions"])
            for b in branches
            if b["first_pair"] is not None
        ),
        team_paired=sum(b["first_pair"] is not None for b in branches),
        supply_visible=sum(b["supply_visible"] for b in branches),
        paired_branches=sum(b["paired_ticks"] > 0 for b in branches),
        collect_branches=sum(b["collect_commands"] > 0 for b in branches),
        repeated_cargo_branches=sum(b["repeated_cargo_ticks"] > 0 for b in branches),
        outcomes=dict(Counter(b["reason"] for b in branches)),
    )
