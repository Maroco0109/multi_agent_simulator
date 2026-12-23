"""CO-04 한 좌석의 지형 기억, 역할 결정, 이동과 제한 방송."""

from collections import Counter
from dataclasses import replace

from mas_sandbox.core.cooperation import (
    CooperationDecision,
    PolicyInput,
    Proposal,
    ReceivedMessage,
    RoleRule,
)
from mas_sandbox.core.models import Position, TileType, yx_key
from mas_sandbox.core.observation import TileView
from mas_sandbox.policies.cooperation_auction import Auction
from mas_sandbox.policies.cooperation_motion import move


def _distance(a: Position, b: Position) -> int:
    return abs(a.x - b.x) + abs(a.y - b.y)


class CooperationAgent:
    """각 판·좌석마다 새로 만든다. 다른 좌석의 기억이나 실행기 상태를 참조하지 않는다."""

    def __init__(self, rule: RoleRule, seed: int, bid_ticks: int, lease_ticks: int):
        self.rule = rule
        self.seed = seed
        self.auction = (
            Auction(bid_ticks, lease_ticks, rule == "REASSIGN")
            if rule in ("AUCTION", "REASSIGN")
            else None
        )
        self.tiles: dict[Position, TileView] = {}
        self.visits: Counter[Position] = Counter()
        self.sent: dict[str, ReceivedMessage] = {}
        self.waited = 0
        self.carried: Counter[Position] = Counter()

    def prepare(self, view: PolicyInput) -> PolicyInput:
        assignment = self.auction.assignment if self.auction else None
        if self.rule == "FIXED":
            assignment = {"A": "LEAD", "B": "SUPPORT", "C": "SCOUT"}[view.agent_id]
        return replace(
            view, role_rule=self.rule, assignment=assignment, memory=tuple(self.tiles.values())
        )

    def confirm(self, message: ReceivedMessage) -> None:
        """자신이 송신에 성공한 발견만 보관한다. 수신자 목록은 알 수 없다."""
        if message.kind == "DISCOVERY":
            self.sent[message.subject] = message

    def _announce(self, view: PolicyInput) -> Proposal | None:
        if view.messages_left == 0:
            return None
        exit_pos = next((t.position for t in view.tiles if t.tile == TileType.EXIT), None)
        for subject, target in (("EXIT", exit_pos), ("CARGO", view.cargo)):
            if target is None or (subject == "CARGO" and view.partner):
                continue
            prev = self.sent.get(subject)
            if prev and prev.target == target and prev.expires_tick > view.tick + 1:
                continue
            if any(
                m.kind == "DISCOVERY"
                and m.subject == subject
                and m.target == target
                and m.expires_tick > view.tick + 1
                for m in view.board
            ):
                continue
            return Proposal(view.agent_id, view.tick, "DISCOVERY", view.tick, target)
        return None

    def _goal(self, view: PolicyInput, role: str | None) -> tuple[str, Position | None]:
        if view.partner:
            # Every surviving seat heard this broadcast or sent it itself.
            shared = (*view.inbox, *self.sent.values())
            exit_pos = next(
                (
                    m.target
                    for m in shared
                    if m.subject == "EXIT"
                    and m.expires_tick > view.tick
                    and isinstance(m.target, Position)
                ),
                None,
            )
            return "CARRY", exit_pos
        if view.energy <= 25 and view.supplies:
            return "SUPPLY", min(
                view.supplies, key=lambda p: (_distance(view.position, p), yx_key(p))
            )
        if role == "SCOUT":
            return "EXPLORE", None
        cargo = view.cargo
        if cargo is None:
            visible = {t.position for t in view.tiles}
            reports = [
                m
                for m in view.board
                if m.kind in ("DISCOVERY", "REQUEST")
                and m.subject == "CARGO"
                and isinstance(m.target, Position)
                and m.target not in visible
            ]
            if reports:
                report = min(reports, key=lambda m: (-m.observed_tick, m.sender))
                assert isinstance(report.target, Position)
                cargo = report.target
        if cargo is None:
            return "EXPLORE", None
        if role is None:
            # Same distance and seat ordering for peers in shared sight.
            candidates = [(_distance(view.position, cargo), view.agent_id)]
            candidates.extend((_distance(p.position, cargo), p.agent_id) for p in view.peers)
            role = "LEAD" if min(candidates)[1] == view.agent_id else "SUPPORT"
        return ("GATHER" if role == "LEAD" else "SUPPORT"), cargo

    def __call__(self, view: PolicyInput) -> CooperationDecision:
        self.tiles.update((t.position, t) for t in view.tiles)
        self.visits[view.position] += 1
        proposal = self.auction.update(view) if self.auction else None
        role = self.auction.assignment if self.auction else view.assignment
        bidding = False
        if self.auction and self.auction.request and role is None and view.messages_left != 0:
            owner, opened = self.auction.request
            bidding = view.tick <= opened + self.auction.bid_ticks
            if bidding:
                role = "LEAD" if owner == view.agent_id else "SUPPORT"
        if proposal is None:
            proposal = self._announce(view)
        goal, target = self._goal(view, role)
        if self.waited >= 3 and not view.partner and not bidding:
            goal, target = "EXPLORE", None
        command = move(view, goal, target, self.visits, self.seed)
        if view.partner and view.cargo:
            self.carried[view.cargo] += 1
            if self.carried[view.cargo] >= 4:
                command = "RELEASE"
        else:
            self.carried.clear()
        if command == "LINK" and self.auction and self.auction.assignment:
            mate = self.auction.assignee if role == "LEAD" else self.auction.leader
            if not any(
                p.agent_id == mate and _distance(p.position, view.position) == 1 for p in view.peers
            ):
                command = "WAIT"
        if command == "LINK" and (bidding or (proposal and proposal.kind == "ASSIGN")):
            command = "WAIT"
        self.waited = self.waited + 1 if command in ("WAIT", "LINK") and not bidding else 0
        if role is None:
            if view.partner:
                role = "LEAD" if view.position == view.cargo else "SUPPORT"
            else:
                role = {"GATHER": "LEAD", "SUPPORT": "SUPPORT"}.get(goal, "SCOUT")
        return CooperationDecision(command, (proposal,) if proposal else (), goal, target, role)
