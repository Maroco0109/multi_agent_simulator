"""검증된 개발 리플레이에서 독립적인 판단 샘플을 순서대로 추출한다."""

import json
from collections.abc import Iterator
from dataclasses import asdict
from typing import Any, Literal

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.core.cooperation import ReceivedMessage
from mas_sandbox.telemetry.cooperation_log import CooperationRun

INPUT_FIELDS = (
    "tick",
    "agent_id",
    "position",
    "energy",
    "tiles",
    "peers",
    "supplies",
    "cargo",
    "partner",
    "memory",
    "inbox",
    "role_rule",
    "assignment",
    "messages_left",
    "choices",
    "vision_radius",
)


def extract_samples(
    run: CooperationRun,
    episode_id: str,
    *,
    split: Literal["development", "evaluation"] = "development",
    excluded_episode_ids: frozenset[str] = frozenset(),
) -> Iterator[dict[str, Any]]:
    """호출자는 배치 분할을 확정하고 평가 판 ID를 제외 목록으로 전달한다.

    입력은 공개 필드만 포함한다. 결과와 팀 종료 사유는 별도 outcome에 둔다.
    원본 로그의 명시적 분할 정보가 없으므로 split을 추측하지 않는다.
    """
    if split != "development" or episode_id in excluded_episode_ids:
        raise ValueError("evaluation episode cannot be exported for training")
    if not episode_id or not run.frames or run.frames[-1].state.reason is None:
        raise ValueError("completed episode and nonempty ID required")
    sent: dict[tuple[str, int], ReceivedMessage] = {}
    for tick, frame in enumerate(run.frames, 1):
        if frame.views.keys() != frame.decisions.keys():
            raise ValueError(f"tick {tick}: missing decision link")
        for name, view in sorted(frame.views.items()):
            result = frame.result
            if result is None or view.tick != tick or view.agent_id != name:
                raise ValueError(f"tick {tick}: missing or mistimed result")
            for msg in view.inbox:
                if sent.get((msg.sender, msg.sequence)) != msg:
                    raise ValueError(f"tick {tick}: missing message link")
                if msg.sender == name or not msg.sent_tick < tick < msg.expires_tick:
                    raise ValueError(f"tick {tick}: invalid delivery time")
            decision = frame.decisions[name]
            if decision.goal not in view.choices:
                raise ValueError(f"tick {tick}: invalid goal")
            data = asdict(view)
            policy_input = {field: data[field] for field in INPUT_FIELDS}
            energy = next((a.energy for a in frame.state.agents if a.agent_id == name), 0)
            sample = {
                "schema_version": "cooperation.sample.v1",
                "key": {"episode_id": episode_id, "agent_id": name, "tick": tick},
                "input": policy_input,
                "action": asdict(decision),
                "outcome": {
                    "elapsed_ticks": 1,
                    "energy_delta": energy - view.energy,
                    "collisions": int(name in result.blocked),
                    "carry_ticks": int(view.partner is not None),
                    "exhausted": name in result.exhausted,
                    "team_result_ref": episode_id,
                },
            }
            # Canonical roundtrip yields plain JSON values without retaining frames.
            yield json.loads(canonical_json(sample))
        if frame.result:
            for message in frame.radio.pending:
                key = (message.sender, message.sequence)
                if key in sent:
                    raise ValueError(f"tick {tick}: duplicate message")
                sent[key] = message
