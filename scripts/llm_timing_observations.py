"""Reconstruct LLM-06.5 carry prompts from a verified rule-carry baseline."""

from mas_sandbox.core.models import Direction
from mas_sandbox.policies.llm_carry import DIRECTIONS, carry_prompt
from mas_sandbox.policies.llm_goal import INTERVAL, MAX_CHOICES, Choice
from mas_sandbox.policies.llm_prompt import GoalPrompt
from mas_sandbox.runner.cooperation_study import layout_hash
from mas_sandbox.runner.llm_goal import simulate
from mas_sandbox.telemetry.cooperation_log import digest, event


def recover(args, group, count_tokens) -> list[GoalPrompt]:
    """Replay recorded goal decisions and recover every scheduled direction observation."""
    spec, initial, _, seat = args
    key = group["episode_id"]
    if group["seat"] != seat or group["layout_hash"] != layout_hash(spec, initial):
        raise ValueError(f"baseline identity mismatch for {key}")

    baseline = group["baseline"]
    goals = iter(baseline["goals"])

    def select(prompt):
        recorded = next(goals, None)
        if recorded is None:
            raise ValueError(f"missing baseline goal for {key}")
        if recorded["labels"] != list(prompt.labels) or recorded["prompt_hash"] != digest(
            prompt.text
        ):
            raise ValueError(f"baseline goal prompt mismatch for {key}")
        label = recorded["label"]
        if type(label) is not int or label not in prompt.labels:
            raise ValueError(f"invalid baseline goal label for {key}")
        return Choice(label, recorded["log_probability"])

    frames, agent = simulate(*args, select, count_tokens=count_tokens)
    opportunities = agent.opportunities
    if next(goals, None) is not None or any(op.fallback for op in opportunities):
        raise ValueError(f"baseline goal replay mismatch for {key}")
    if [(op.tick, op.event) for op in opportunities] != [
        (record["tick"], record["event"]) for record in baseline["goals"]
    ]:
        raise ValueError(f"baseline goal tick or event mismatch for {key}")

    chain = digest((key, seat, spec.seed))
    prompts, points = [], []
    for frame in frames:
        tick = frame.state.tick
        chain = event(frame, tick, key, chain)["checksum"]
        if len(points) == MAX_CHOICES or (points and tick - points[-1][0] < INTERVAL):
            continue
        view = frame.views.get(seat)
        if view is None or view.partner is None:
            continue
        original = frame.decisions[seat].command
        if not isinstance(original, Direction) or frame.decisions[view.partner].command != original:
            continue
        prompt = carry_prompt(view)
        if prompt is not None:
            points.append((tick, original.name, [DIRECTIONS[i].name for i in prompt.labels]))
            prompts.append(prompt)

    final = frames[-1]
    outcome = dict(
        checksum=chain,
        ticks=final.state.tick,
        reason=final.state.reason,
        reward=int(final.state.reason == "DELIVERED"),
        sent=final.radio.sent_count,
        energy=sum(a.energy for a in final.state.agents),
    )
    if any(baseline[k] != value for k, value in outcome.items()):
        raise ValueError(f"baseline trajectory mismatch for {key}")
    if points != [(s["tick"], s["original"], s["allowed"]) for s in group["states"]]:
        raise ValueError(f"baseline intervention opportunities mismatch for {key}")
    return prompts
