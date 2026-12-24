"""Run an autonomous team with one optional high-level selector."""

from collections import Counter
from collections.abc import Callable, Mapping

from mas_sandbox.core.communication import RadioState
from mas_sandbox.core.transport import TransportSpec, TransportState
from mas_sandbox.policies.llm_goal import GoalAgent, Selector
from mas_sandbox.runner.cooperation import CooperationFrame, advance, make_team
from mas_sandbox.scenarios.cooperation import CooperationConfig


def simulate(
    spec: TransportSpec,
    initial: TransportState,
    config: CooperationConfig,
    seat: str,
    selector: Selector | None,
    *,
    schedule: Mapping[int, tuple[str, ...]] | None = None,
    count_tokens: Callable[[str], int] | None = None,
) -> tuple[tuple[CooperationFrame, ...], GoalAgent]:
    """With no selector, audit the instrumented policy against B on every tick."""
    team, limits = make_team("B", config, spec.seed)
    if seat not in team:
        raise ValueError("invalid controlled seat")
    agent = GoalAgent(spec.seed, config.bid_ticks, config.lease_ticks, selector, count_tokens)
    team[seat] = agent
    reference = make_team("B", config, spec.seed)[0] if selector is None else None
    frames = []
    state, radio = initial, RadioState()
    while not state.reason:
        departures = (schedule or {}).get(state.tick + 1, ())
        frame = advance(spec, state, radio, team, limits, departures=departures)
        if reference is not None:
            expected = advance(spec, state, radio, reference, limits, departures=departures)
            original = reference[seat]
            if frame != expected or any(
                getattr(agent, key) != getattr(original, key)
                for key in ("tiles", "visits", "sent", "waited", "carried")
            ):
                raise ValueError(f"B mismatch at tick {state.tick + 1}")
        frames.append(frame)
        state, radio = frame.state, frame.radio
        agent.finish_tick(
            active=any(a.agent_id == seat for a in state.agents),
            paired=seat in (state.pair or ()),
        )
    if agent.visits != Counter(f.views[seat].position for f in frames if seat in f.views):
        raise ValueError("visit count mismatch")
    return tuple(frames), agent
