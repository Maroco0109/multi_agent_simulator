"""CO-03 제한 방송. 정책에는 개인별 수신함만 전달한다."""

from collections.abc import Mapping
from dataclasses import asdict, dataclass, replace

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.core.cooperation import MessageKind, PolicyInput, ReceivedMessage
from mas_sandbox.core.models import Position, TileType


@dataclass(frozen=True)
class RadioLimits:
    enabled: bool = True
    per_tick: int = 1
    per_episode: int | None = 20
    max_bytes: int = 256
    ttl: int = 10

    def __post_init__(self) -> None:
        values: tuple[int, ...] = (self.per_tick, self.max_bytes, self.ttl)
        if self.per_episode is not None:
            values += (self.per_episode,)
        if any(type(n) is not int or n < 1 for n in values):
            raise ValueError("통신 한도는 양의 정수여야 한다")


@dataclass(frozen=True)
class Proposal:
    sender: str
    sequence: int
    kind: MessageKind
    observed_tick: int
    target: Position | str
    bid: int | None = None


@dataclass(frozen=True)
class Rejection:
    sender: str
    sequence: int
    reason: str


@dataclass(frozen=True)
class RadioState:
    tick: int = 0
    closed: bool = True
    boxes: tuple[tuple[str, tuple[ReceivedMessage, ...]], ...] = ()
    pending: tuple[ReceivedMessage, ...] = ()
    rejections: tuple[Rejection, ...] = ()
    counts: tuple[tuple[str, int], ...] = ()
    last_sequences: tuple[tuple[str, int], ...] = ()
    received_count: int = 0
    sent_bytes: int = 0

    @property
    def sent_count(self) -> int:
        return sum(count for _, count in self.counts)

    def inbox(self, agent_id: str) -> tuple[ReceivedMessage, ...]:
        return dict(self.boxes)[agent_id]

    def remaining(self, agent_id: str, limits: RadioLimits) -> int | None:
        if not limits.enabled:
            return 0
        if limits.per_episode is None:
            return None
        return max(0, limits.per_episode - dict(self.counts).get(agent_id, 0))


def begin_tick(state: RadioState, tick: int, active: tuple[str, ...]) -> RadioState:
    """전이와 예정 이탈 후 살아 있는 수신자에게만 한 번 전달한다."""
    if not state.closed or tick != state.tick + 1 or len(set(active)) != len(active):
        raise ValueError("수신 단계 또는 좌석 오류")
    previous = dict(state.boxes)
    boxes = []
    received = state.received_count
    for name in sorted(active):
        kept = tuple(m for m in previous.get(name, ()) if m.expires_tick > tick)
        new = tuple(m for m in state.pending if m.sender != name and m.expires_tick > tick)
        boxes.append((name, kept + new))
        received += len(new)
    return replace(
        state,
        tick=tick,
        closed=False,
        boxes=tuple(boxes),
        pending=(),
        rejections=(),
        received_count=received,
    )


def wire_bytes(message: ReceivedMessage) -> int:
    """수신 틱은 수신자가 부여하므로 전송량에서 제외한다."""
    data = asdict(message)
    del data["received_tick"]
    return len(canonical_json(data).encode("utf-8"))


def _authorized(p: Proposal, view: PolicyInput) -> bool:
    """관측과 수신 이력으로 증명할 수 있는 사실만 제안할 수 있다."""
    if p.kind != "BID" and p.bid is not None:
        return False
    if p.kind in ("DISCOVERY", "REQUEST"):
        if not isinstance(p.target, Position) or any(type(v) is not int for v in p.target):
            return False
        return p.target == view.cargo or (
            p.kind == "DISCOVERY"
            and any(t.tile == TileType.EXIT and t.position == p.target for t in view.tiles)
        )
    if p.kind == "BID":
        # CO-04에서 경로 비용을 확장하기 전까지는 공개된 맨해튼 거리만 허용한다.
        return (
            isinstance(p.target, Position)
            and all(type(v) is int for v in p.target)
            and type(p.bid) is int
            and any(m.kind == "REQUEST" and m.target == p.target for m in view.board)
            and p.bid == abs(view.position.x - p.target.x) + abs(view.position.y - p.target.y)
        )
    if p.kind == "ASSIGN":
        return any(
            m.kind == "BID"
            and m.sender == p.target
            and m.request is not None
            and m.request[0] == view.agent_id
            for m in view.board
        )
    return (
        p.kind == "RELEASE"
        and p.target == view.agent_id
        and (view.assignment is not None or view.partner is not None)
    )


def _message(p: Proposal, view: PolicyInput, ttl: int) -> ReceivedMessage:
    is_exit = p.kind == "DISCOVERY" and p.target != view.cargo
    request = None
    if p.kind == "BID":
        source = next(m for m in view.board if m.kind == "REQUEST" and m.target == p.target)
        request = (source.sender, source.sequence)
    elif p.kind == "ASSIGN":
        request = next(m.request for m in view.board if m.kind == "BID" and m.sender == p.target)
    return ReceivedMessage(
        p.sender,
        p.sequence,
        p.kind,
        p.observed_tick,
        view.tick,
        view.tick + 1,
        p.observed_tick + ttl,
        p.target,
        p.bid,
        "EXIT" if is_exit else "CARGO",
        request,
    )


def broadcast(
    state: RadioState,
    limits: RadioLimits,
    views: Mapping[str, PolicyInput],
    proposals: Mapping[str, tuple[Proposal, ...]],
) -> RadioState:
    """모든 정책의 제안을 모은 뒤 한 번 호출한다. 발신자 내부의 제안 순서는 유지한다."""
    if state.closed or views.keys() != dict(state.boxes).keys():
        raise ValueError("송신 단계 또는 좌석 오류")
    for name, view in views.items():
        if view.tick != state.tick or view.agent_id != name or view.inbox != state.inbox(name):
            raise ValueError("판단 시점과 수신함 불일치")
    counts = dict(state.counts)
    sequences = dict(state.last_sequences)
    pending = []
    rejected = []
    total = state.sent_bytes
    for name in sorted(proposals):
        accepted = 0
        for p in proposals[name]:
            reason = ""
            if not limits.enabled:
                reason = "DISABLED"
            elif name not in views or p.sender != name:
                reason = "FORGED"
            elif (
                type(p.sequence) is not int
                or not 0 <= p.sequence < 2**63
                or type(p.observed_tick) is not int
            ):
                reason = "INVALID"
            elif p.sequence <= sequences.get(name, -1):
                reason = "DUPLICATE"
            elif p.observed_tick + limits.ttl <= state.tick + 1:
                reason = "EXPIRED"
            elif p.observed_tick != state.tick or not _authorized(p, views[name]):
                reason = "UNVERIFIED"
            elif accepted >= limits.per_tick:
                reason = "TICK_LIMIT"
            elif limits.per_episode is not None and counts.get(name, 0) >= limits.per_episode:
                reason = "EPISODE_LIMIT"
            else:
                message = _message(p, views[name], limits.ttl)
                size = wire_bytes(message)
                if size > limits.max_bytes:
                    reason = "TOO_LARGE"
                else:
                    pending.append(message)
                    total += size
                    accepted += 1
                    counts[name] = counts.get(name, 0) + 1
                    sequences[name] = p.sequence
            if reason:
                rejected.append(Rejection(name, p.sequence, reason))
    return replace(
        state,
        closed=True,
        pending=tuple(pending),
        rejections=tuple(rejected),
        counts=tuple(sorted(counts.items())),
        last_sequences=tuple(sorted(sequences.items())),
        sent_bytes=total,
    )
