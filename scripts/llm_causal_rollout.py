"""LLM-06.4: enumerate one-tick interventions on an unmodified rule trajectory."""

from dataclasses import asdict, replace

from llm_rollout import TechnicalFailure

from mas_sandbox.core.communication import RadioState
from mas_sandbox.core.models import Direction
from mas_sandbox.policies.llm_carry import DIRECTIONS, carry_prompt
from mas_sandbox.policies.llm_goal import INTERVAL, MAX_CHOICES, GoalAgent
from mas_sandbox.runner.cooperation import make_team, observe, resolve_turn
from mas_sandbox.telemetry.cooperation_log import digest, event


def policy_state(agent):
    # Team B has no auction or mutable RNG. Movement and linking derive ties from
    # the episode seed and state. Preserve insertion order of remembered tiles.
    if agent.auction is not None:
        raise ValueError("expected autonomous policy")
    data = dict(
        seed=agent.seed,
        rule=agent.rule,
        tiles=[asdict(t) for t in agent.tiles.values()],
        visits=list(agent.visits.items()),
        carried=list(agent.carried.items()),
        sent=[asdict(m) for m in agent.sent.values()],
        waited=agent.waited,
    )
    if isinstance(agent, GoalAgent):
        data.update(
            held=agent.held,
            last_cargo=agent._last_cargo,
            last_supply=agent._last_supply,
            paired=agent._paired,
            opportunities=[
                {**asdict(op), "log_probability": str(op.log_probability)}
                for op in agent.opportunities
            ],
        )
    return data


def candidate(turn, decisions, seat, team, chain):
    view = turn.views.get(seat)
    if not view or not view.partner:
        return None
    original = decisions[seat].command
    if not isinstance(original, Direction) or decisions[view.partner].command != original:
        return None
    prompt = carry_prompt(view)
    if prompt is None:
        return None
    fork = digest(
        (
            chain,
            asdict(turn),
            {k: asdict(v) for k, v in decisions.items()},
            {k: policy_state(v) for k, v in team.items()},
        )
    )
    return dict(
        tick=view.tick,
        fork=fork,
        original=original.name,
        allowed=[DIRECTIONS[i].name for i in prompt.labels],
    )


def trajectory(args, key, select, count_tokens, sample, intervention=None):
    """Start from the original world each time. Never discover forks on a branch."""
    spec, state, config, seat = args
    team, limits = make_team("B", config, spec.seed)
    agent = GoalAgent(spec.seed, config.bid_ticks, config.lease_ticks, select, count_tokens)
    team[seat] = agent
    radio = RadioState()
    chain = digest((key, seat, spec.seed))
    points = []
    applied = None
    while not state.reason:
        sample()
        turn = observe(spec, state, radio, limits, ())
        for name, view in turn.views.items():
            turn.views[name] = team[name].prepare(view)
        decisions = {name: team[name](v) for name, v in turn.views.items()}
        if agent.opportunities and agent.opportunities[-1].fallback:
            raise TechnicalFailure(agent.opportunities[-1].fallback)

        tick = state.tick + 1
        force = intervention is not None and tick == intervention[0]["tick"]
        if force:
            point, command = intervention
            if candidate(turn, decisions, seat, team, chain) != point:
                raise ValueError("causal fork mismatch")
            if command not in point["allowed"]:
                raise ValueError("direction outside the shared menu")
            direction = Direction[command]
            for name in (seat, turn.views[seat].partner):
                decisions[name] = replace(decisions[name], command=direction)
        elif (
            intervention is None
            and len(points) < MAX_CHOICES
            and (not points or tick - points[-1]["tick"] >= INTERVAL)
        ):
            point = candidate(turn, decisions, seat, team, chain)
            if point:
                points.append(point)

        frame = resolve_turn(spec, turn, decisions, limits)
        if force:
            moved = frame.state.cargo != state.cargo
            blocked = seat in frame.result.blocked
            if moved == blocked or (moved and frame.state.cargo != state.cargo.moved(direction)):
                raise ValueError("inconsistent transport outcome")
            applied = dict(
                tick=tick, fork=point["fork"], command=command, moved=moved, blocked=blocked
            )
        chain = event(frame, tick, key, chain)["checksum"]
        state, radio = frame.state, frame.radio
        for message in radio.pending:
            team[message.sender].confirm(message)
        agent.finish_tick(
            active=any(a.agent_id == seat for a in state.agents), paired=seat in (state.pair or ())
        )
    if intervention is not None and not applied:
        raise ValueError("trajectory ended before intervention")
    result = dict(
        checksum=chain,
        ticks=state.tick,
        reason=state.reason,
        reward=int(state.reason == "DELIVERED"),
        sent=radio.sent_count,
        energy=sum(a.energy for a in state.agents),
        goals=[
            dict(
                tick=op.tick,
                event=op.event,
                prompt_hash=digest(op.prompt.text),
                labels=list(op.labels),
                label=op.proposed,
                log_probability=op.log_probability,
            )
            for op in agent.opportunities
        ],
    )
    return result | (applied or {}), points


def collect(args, row, version, select, count_tokens, sample):
    key = row["episode_id"]
    params = (args, key, select, count_tokens, sample)
    baseline, points = trajectory(*params)
    states = []
    for point in points:
        branches = []
        for command in point["allowed"]:
            branch, _ = trajectory(*params, (point, command))
            if command == point["original"] and any(branch[k] != v for k, v in baseline.items()):
                raise ValueError("original direction failed to reproduce baseline")
            branches.append(branch)
        states.append(dict(**point, branches=branches))
    return dict(
        episode_id=key,
        terrain=row["terrain"],
        seat=row["seat"],
        layout_hash=row["layout_hash"],
        version=version,
        baseline=baseline,
        states=states,
    )
