"""LLM-06.6: enumerate at most two adjacent joint moves from the same initial world."""

from dataclasses import replace

from llm_causal_rollout import candidate
from llm_rollout import TechnicalFailure

from mas_sandbox.core.communication import RadioState
from mas_sandbox.core.models import Direction, TileType
from mas_sandbox.policies.llm_carry import carry_prompt
from mas_sandbox.policies.llm_goal import GoalAgent
from mas_sandbox.runner.cooperation import make_team, observe, resolve_turn
from mas_sandbox.telemetry.cooperation_log import digest, event


def energy(state):
    return sum(a.energy for a in state.agents)


def distance(grid, cargo):
    return min(
        abs(x - cargo.x) + abs(y - cargo.y)
        for y, row in enumerate(grid.tiles)
        for x, tile in enumerate(row)
        if tile == TileType.EXIT
    )


def trajectory(args, key, select, count_tokens, sample, path):
    """Find the first decision, or the next one exactly one tick after the first override."""
    spec, state, config, seat = args
    team, limits = make_team("B", config, spec.seed)
    agent = GoalAgent(spec.seed, config.bid_ticks, config.lease_ticks, select, count_tokens)
    team[seat] = agent
    radio = RadioState()
    chain = digest((key, seat, spec.seed))
    start = window = next_choice = None
    applied = []
    blocks = 0
    while not state.reason:
        sample()
        turn = observe(spec, state, radio, limits, ())
        for name, view in turn.views.items():
            turn.views[name] = team[name].prepare(view)
        decisions = {name: team[name](v) for name, v in turn.views.items()}
        if agent.opportunities and agent.opportunities[-1].fallback:
            raise TechnicalFailure(agent.opportunities[-1].fallback)

        direction = None
        if start is None or (len(path) and state.tick == start.tick + 1):
            point = candidate(turn, decisions, seat, team, chain)
            if point is not None:
                if start is None:
                    start = state
                index = state.tick - start.tick
                if index < len(path):
                    expected, command = path[index]
                    if point != expected or command not in point["allowed"]:
                        raise ValueError("sequence fork or command mismatch")
                    direction = Direction[command]
                    for name in (seat, turn.views[seat].partner):
                        decisions[name] = replace(decisions[name], command=direction)
                else:
                    next_choice = point, carry_prompt(turn.views[seat])

        frame = resolve_turn(spec, turn, decisions, limits)
        after = frame.state
        if start is not None and window is None:
            blocked = seat in frame.result.blocked
            blocks += int(blocked)
            if direction is not None:
                expected_pos = state.cargo if blocked else state.cargo.moved(direction)
                if after.cargo != expected_pos:
                    raise ValueError("unexpected joint transport")
                applied.append(
                    dict(tick=after.tick, fork=point["fork"], command=command, blocked=blocked)
                )
            if after.reason or after.tick == start.tick + 2:
                window = dict(
                    terminal=bool(after.reason),
                    progress=distance(spec.grid, start.cargo) - distance(spec.grid, after.cargo),
                    energy_used=energy(start) - energy(after),
                    blocks=blocks,
                )
        chain = event(frame, after.tick, key, chain)["checksum"]
        state, radio = after, frame.radio
        for message in radio.pending:
            team[message.sender].confirm(message)
        agent.finish_tick(
            active=any(a.agent_id == seat for a in state.agents), paired=seat in (state.pair or ())
        )
    if len(applied) != len(path):
        raise ValueError("sequence ended before a requested intervention")
    return dict(
        checksum=chain,
        ticks=state.tick,
        reason=state.reason,
        reward=int(state.reason == "DELIVERED"),
        sent=radio.sent_count,
        energy=energy(state),
        window=window,
        applied=applied,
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
    ), next_choice


def collect(args, row, version, select, count_tokens, sample, probe):
    """Recompute each suffix's menu on its own prefix. Do not pass rewards to the policy."""

    def expand(path):
        outcome, choice = trajectory(args, row["episode_id"], select, count_tokens, sample, path)
        node = None
        if choice is not None:
            point, prompt = choice
            sample()
            node = dict(**point, **probe(prompt), branches=[])
            for command in point["allowed"]:
                child = expand((*path, (point, command)))
                node["branches"].append(child)
        return dict(outcome=outcome, choice=node)

    return dict(
        episode_id=row["episode_id"],
        terrain=row["terrain"],
        seat=row["seat"],
        layout_hash=row["layout_hash"],
        version=version,
        **expand(()),
    )
