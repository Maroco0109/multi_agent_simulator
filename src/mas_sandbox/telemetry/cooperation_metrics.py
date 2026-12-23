"""CO-06 판별 지표. 정지 반복과 화물 이동 후 재방문을 구분한다."""

from mas_sandbox.core.models import Position
from mas_sandbox.core.transport import TransportState
from mas_sandbox.telemetry.cooperation_log import CooperationRun


def episode_metrics(
    run: CooperationRun, initial: TransportState, departure: tuple[int, str] | None
) -> dict[str, int | str | float | None]:
    if not run.frames or run.frames[-1].state.reason is None:
        raise ValueError("완료된 판이 필요하다")
    last = run.frames[-1]
    metrics: dict[str, int | str | float | None] = {
        "success": int(last.state.reason == "DELIVERED"),
        "ticks": last.state.tick,
        "reason": last.state.reason,
        "departure_injected": 0,
        "departure_carrier": 0,
        "departure_assigned": 0,
        "reassignment_delay": None,
        "recovery_success": None,
    }
    individual: dict[str, set[Position]] = {}
    visited: set[Position] = set()
    duplicates = visits = collisions = exhausted = paired = moves = revisits = stationary = 0
    cargo_seen = {initial.cargo}
    proposed = rejected = eligible = received = 0
    previous = initial
    injection_tick: int | None = None
    for index, frame in enumerate(run.frames):
        tick = previous.tick + 1
        if departure and departure[0] == tick and departure[1] in frame.departures:
            injection_tick = tick
            name = departure[1]
            carrier = name in (previous.pair or ())
            assigned = False
            if index:
                prior = run.frames[index - 1]
                assigned = any(
                    view.assignment in ("LEAD", "SUPPORT")
                    for seat, view in prior.views.items()
                    if seat == name
                ) or any(
                    m.kind == "ASSIGN" and (m.target == name or m.sender == name)
                    for m in (
                        *prior.radio.pending,
                        *(m for _, box in prior.radio.boxes for m in box),
                    )
                )
            metrics.update(
                departure_injected=1,
                departure_carrier=int(carrier),
                departure_assigned=int(assigned),
            )
        if (
            injection_tick is not None
            and metrics["reassignment_delay"] is None
            and (metrics["departure_assigned"] or metrics["departure_carrier"])
        ):
            if frame.result and any(
                m.kind == "ASSIGN"
                and m.target in frame.views
                and m.request
                and m.request[1] >= injection_tick
                for m in frame.radio.pending
            ):
                metrics["reassignment_delay"] = tick - injection_tick
        # Same-tick first visits are ordered by seat ID. Exactly one team-first visit wins.
        for name, view in sorted(frame.views.items()):
            seen = individual.setdefault(name, set())
            if view.position not in seen:
                visits += 1
                duplicates += int(view.position in visited)
                seen.add(view.position)
                visited.add(view.position)
        if frame.result:
            collisions += len(frame.result.blocked)
            exhausted += len(frame.result.exhausted)
            paired += int(frame.state.pair is not None)
            proposed += sum(len(d.messages) for d in frame.decisions.values())
            rejected += len(frame.radio.rejections)
            if frame.state.cargo != previous.cargo:
                moves += 1
                revisits += int(frame.state.cargo in cargo_seen)
                cargo_seen.add(frame.state.cargo)
            else:
                stationary += int(any(v.partner for v in frame.views.values()))
        if index and frame.views:
            pending = run.frames[index - 1].radio.pending
            eligible += sum(
                1
                for m in pending
                for name in frame.views
                if name != m.sender and m.expires_tick > tick
            )
        received = frame.radio.received_count
        previous = frame.state
    affected = bool(metrics["departure_carrier"] or metrics["departure_assigned"])
    if injection_tick is not None and affected:
        metrics["recovery_success"] = metrics["success"]
    metrics.update(
        collision_agent_ticks=collisions,
        exhausted_agents=exhausted,
        paired_ticks=paired,
        cargo_moves=moves,
        cargo_revisits=revisits,
        cargo_positions=len(cargo_seen),
        stationary_carry_ticks=stationary,
        individual_first_visits=visits,
        duplicate_first_visits=duplicates,
        duplicate_exploration_rate=duplicates / visits if visits else 0.0,
        sent=last.radio.sent_count,
        received=received,
        sent_bytes=last.radio.sent_bytes,
        proposed=proposed,
        rejected=rejected,
        rejection_rate=rejected / proposed if proposed else 0.0,
        eligible_deliveries=eligible,
        delivery_rate=received / eligible if eligible else None,
        failure_stage=("NONE" if metrics["success"] else "TRANSPORT" if paired else "ASSEMBLY"),
    )
    for name in sorted(a.agent_id for a in initial.agents):
        metrics[f"carry_ticks_{name}"] = sum(
            int(name in (frame.state.pair or ())) for frame in run.frames if frame.result
        )
    return metrics
