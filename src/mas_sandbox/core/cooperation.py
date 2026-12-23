"""CO-01 협력 정책의 판단 직전 입력."""

from dataclasses import dataclass
from typing import Literal

from mas_sandbox.core.models import Position
from mas_sandbox.core.observation import AgentView, TileView

type MessageKind = Literal["DISCOVERY", "REQUEST", "BID", "ASSIGN", "RELEASE"]


@dataclass(frozen=True)
class ReceivedMessage:
    sender: str
    sequence: int
    kind: MessageKind
    observed_tick: int
    sent_tick: int
    received_tick: int
    expires_tick: int
    target: Position | str
    bid: int | None = None
    subject: Literal["CARGO", "EXIT"] = "CARGO"
    request: tuple[str, int] | None = None


@dataclass(frozen=True)
class PolicyInput:
    """당사자가 아는 정보만 담는다. 만료 틱은 유효 구간에서 제외한다."""

    tick: int
    agent_id: str
    position: Position
    energy: int
    tiles: tuple[TileView, ...]
    peers: tuple[AgentView, ...]
    supplies: tuple[Position, ...]
    cargo: Position | None
    partner: str | None
    memory: tuple[TileView, ...]
    inbox: tuple[ReceivedMessage, ...]
    role_rule: Literal["AUTONOMOUS", "FIXED", "AUCTION", "REASSIGN"]
    assignment: str | None
    messages_left: int | None  # F군의 판당 무제한은 None, A군은 0
    choices: tuple[str, ...]

    def __post_init__(self) -> None:
        if self.messages_left is not None and self.messages_left < 0:
            raise ValueError("음수 통신 예산")
        for msg in self.inbox:
            if not (
                msg.observed_tick <= msg.sent_tick
                and msg.sent_tick + 1 == msg.received_tick <= self.tick < msg.expires_tick
            ):
                raise ValueError("유효 수신 구간 밖의 메시지")

    @property
    def board(self) -> tuple[ReceivedMessage, ...]:
        return information_board(self.inbox)


def information_board(inbox: tuple[ReceivedMessage, ...]) -> tuple[ReceivedMessage, ...]:
    """발견은 대상별, 역할 메시지는 종류·발신자별로 최신 한 건만 남긴다."""
    latest: dict[tuple[str, str], ReceivedMessage] = {}
    for m in sorted(inbox, key=lambda m: (-m.observed_tick, m.sender, -m.sequence)):
        key = m.kind, m.subject if m.kind == "DISCOVERY" else m.sender
        latest.setdefault(key, m)
    return tuple(latest[key] for key in sorted(latest))
