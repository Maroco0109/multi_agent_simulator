"""Paired rule-carry control and four stochastic direction trajectories on one layout."""

from dataclasses import asdict, replace
from time import perf_counter

from llm_frozen import predict, world
from llm_rloo import GROUP_SIZE, advantages, objective
from llm_rollout import TechnicalFailure, classify
from llm_sft import TIMEOUT

from mas_sandbox.core.communication import RadioState
from mas_sandbox.core.models import Direction
from mas_sandbox.core.rng import DeterministicRng, derive_seed
from mas_sandbox.policies.llm_carry import DIRECTIONS, carry_prompt
from mas_sandbox.policies.llm_goal import INTERVAL, MAX_CHOICES, Choice, GoalAgent
from mas_sandbox.policies.llm_prompt import TOKEN_LIMIT
from mas_sandbox.runner.cooperation import make_team, observe, resolve_turn
from mas_sandbox.runner.llm_goal import simulate
from mas_sandbox.telemetry.cooperation_log import digest, event

SEED = 6104


def joint_step(view, decisions, choose):
    """Only substitute a joint translation for an agreed joint translation.

    The B agents have each proposed once. Their per-tick counters distinguish
    WAIT/LINK from motion, never one direction from another.
    """
    if not view or not view.partner:
        return None
    original = decisions[view.agent_id].command
    if not isinstance(original, Direction) or original != decisions[view.partner].command:
        return None
    prompt = carry_prompt(view)
    if prompt is None:
        return None
    record = choose(prompt)
    label = record["label"]
    if type(label) is not int or label not in prompt.labels:
        raise TechnicalFailure("invalid carry direction")
    direction = DIRECTIONS[label]
    for name in (view.agent_id, view.partner):
        decisions[name] = replace(decisions[name], command=direction)
    return dict(**record, tick=view.tick, command=direction.name, original=original.name)


def simulate_carry(args, select, count_tokens, choose):
    spec, state, config, seat = args
    team, limits = make_team("B", config, spec.seed)
    agent = GoalAgent(spec.seed, config.bid_ticks, config.lease_ticks, select, count_tokens)
    team[seat] = agent
    radio = RadioState()
    frames, actions = [], []
    while not state.reason:
        turn = observe(spec, state, radio, limits, ())
        for name, view in turn.views.items():
            turn.views[name] = team[name].prepare(view)
        decisions = {name: team[name](v) for name, v in turn.views.items()}
        view = turn.views.get(seat)
        action = None
        if len(actions) < MAX_CHOICES and (
            not actions or turn.state.tick + 1 - actions[-1]["tick"] >= INTERVAL
        ):
            action = joint_step(view, decisions, choose)
        frame = resolve_turn(spec, turn, decisions, limits)
        if action:
            moved = frame.state.cargo != state.cargo
            blocked = seat in frame.result.blocked
            if moved == blocked or (
                moved and frame.state.cargo != state.cargo.moved(decisions[seat].command)
            ):
                raise ValueError("carry translation does not match physical result")
            actions.append(dict(**action, moved=moved, blocked=blocked))
        frames.append(frame)
        state, radio = frame.state, frame.radio
        for message in radio.pending:
            team[message.sender].confirm(message)
        agent.finish_tick(
            active=any(a.agent_id == seat for a in state.agents), paired=seat in (state.pair or ())
        )
    return frames, agent, actions


def prefix(chain, frame):
    return digest((chain, {name: asdict(v) for name, v in frame.views.items()}))


def trajectory(model, monitor, args, key, branch, timings, control=None):
    rng = DeterministicRng(derive_seed(SEED, key, branch))
    goals = []

    def select(prompt):
        monitor.sample()
        record = predict(model, prompt)
        elapsed = record.pop("seconds")
        timings["goal"].append(elapsed)
        if elapsed > TIMEOUT:
            raise TimeoutError
        goals.append(record)
        return Choice(record["label"], record["log_probability"])

    def choose(prompt):
        monitor.sample()
        if model.count_tokens(prompt.text) > TOKEN_LIMIT:
            raise TechnicalFailure("direction prompt exceeds budget")
        start = perf_counter()
        action = model.draw(prompt, rng.randbelow(1 << 53) / 2**53)
        elapsed = perf_counter() - start
        timings["direction"].append(elapsed)
        if elapsed > TIMEOUT:
            raise TechnicalFailure("direction timeout")
        return action

    if control is None:
        frames, agent = simulate(*args, select, count_tokens=model.count_tokens)
        actions = []
    else:
        frames, agent, actions = simulate_carry(args, select, model.count_tokens, choose)
    for op in agent.opportunities:
        if op.fallback:
            raise TechnicalFailure(op.fallback)
    for op, g in zip(agent.opportunities, goals, strict=True):
        g.update(tick=op.tick, event=op.event)
    seat = args[-1]
    chain = digest((key, seat))
    fork = None
    for tick, frame in enumerate(frames, 1):
        if actions and tick == actions[0]["tick"]:
            fork = prefix(chain, frame)
            if tick > len(control) or fork != prefix(chain, control[tick - 1]):
                raise ValueError("baseline observations differ at fork")
        if (
            control is not None
            and fork is None
            and (tick > len(control) or frame != control[tick - 1])
        ):
            raise ValueError("diverged before direction choice")
        chain = event(frame, tick, key, chain)["checksum"]
    if control is not None and not actions and len(frames) != len(control):
        raise ValueError("no-choice episode length changed")
    final = frames[-1]
    if final.state.reason not in ("DELIVERED", "TIMEOUT", "INSUFFICIENT_AGENTS"):
        raise ValueError("incomplete trajectory")
    return dict(
        branch=branch,
        seed=rng.seed,
        goals=goals,
        decisions=actions,
        fork=fork,
        checksum=chain,
        ticks=len(frames),
        sent=final.radio.sent_count,
        energy=sum(a.energy for a in final.state.agents),
        reason=final.state.reason,
        reward=int(final.state.reason == "DELIVERED"),
    ), frames


def collect(model, monitor, config, panel, row, timings):
    key = row["episode_id"]
    args = world(config, panel, row)
    baseline, frames = trajectory(model, monitor, args, key, -1, timings)
    branches = []
    for i in range(GROUP_SIZE):
        monitor.sample()
        branch, _ = trajectory(model, monitor, args, key, i, timings, frames)
        branches.append(branch)
    rewards = [b["reward"] for b in branches]
    logs = [[a["log_probability"] for a in b["decisions"]] for b in branches]
    return dict(
        episode_id=key,
        terrain=row["terrain"],
        seat=row["seat"],
        layout_hash=row["layout_hash"],
        version=model.version,
        kind=classify(branches),
        baseline=baseline,
        branches=branches,
        advantages=list(advantages(rewards)),
        loss=objective(rewards, logs),
    )
