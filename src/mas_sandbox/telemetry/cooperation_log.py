"""CO-05 공통 기록 형식. 시간·경로를 제외한 결정론적 틱 기록."""

from dataclasses import asdict, dataclass, replace

from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.core.communication import RadioState
from mas_sandbox.core.transport import TransportSpec
from mas_sandbox.runner.cooperation import CooperationFrame
from mas_sandbox.telemetry.cooperation import DecisionKey, DecisionOutcome

VERSION = "cooperation.run.v1"
HEADER = "cooperation.json"


@dataclass(frozen=True)
class CooperationRun:
    spec: TransportSpec
    frames: tuple[CooperationFrame, ...]
    checksum: str


def digest(value: object) -> str:
    return sha256_hex(canonical_json(value))


def event(frame: CooperationFrame, tick: int, run_id: str, previous: str) -> dict[str, object]:
    """한 틱의 판단과 결과를 같은 키에 연결한다. 누적 기억은 재생 시 복원한다."""
    seats = {}
    energy = {a.agent_id: a.energy for a in frame.state.agents}
    for name, v in frame.views.items():
        decision = frame.decisions[name]
        key = DecisionKey(run_id, "1", tick, name, tick)
        result = frame.result
        assert result is not None
        outcome = DecisionOutcome(
            key,
            1,
            energy.get(name, 0) - v.energy,
            int(name in result.blocked),
            int(v.partner is not None),
        )
        seats[name] = {
            "observation": asdict(replace(v, memory=(), inbox=())),
            "received": [(m.sender, m.sequence) for m in v.inbox],
            "decision": asdict(decision),
            "outcome": asdict(outcome),
        }
    radio = frame.radio
    body: dict[str, object] = {
        "tick": tick,
        "departures": frame.departures,
        "seats": seats,
        "sent": [asdict(m) for m in radio.pending] if frame.result else [],
        "rejected": [asdict(r) for r in radio.rejections] if frame.result else [],
        "state": asdict(frame.state),
        "disagreed": frame.result.disagreed if frame.result else False,
        "exhausted": frame.result.exhausted if frame.result else (),
        "state_checksum": digest(asdict(frame.state)),
        "radio_checksum": digest(asdict(radio)),
    }
    body["checksum"] = digest((previous, body))
    return body


def summary(frame: CooperationFrame, checksum: str) -> dict[str, object]:
    radio: RadioState = frame.radio
    return {
        "ticks": frame.state.tick,
        "reason": frame.state.reason,
        "sent": radio.sent_count,
        "received": radio.received_count,
        "bytes": radio.sent_bytes,
        "checksum": checksum,
    }
