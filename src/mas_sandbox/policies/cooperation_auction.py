"""Local auction leases based only on received messages and visible progress."""

from mas_sandbox.core.cooperation import PolicyInput, Proposal, bid_cost
from mas_sandbox.core.models import Position


class Auction:
    def __init__(self, bid_ticks: int, lease_ticks: int, reassign: bool):
        if bid_ticks < 1 or lease_ticks < 1:
            raise ValueError("positive auction durations required")
        self.bid_ticks = bid_ticks
        self.lease_ticks = lease_ticks
        self.reassign = reassign
        self.assignment: str | None = None
        self.assignee: str | None = None
        self.leader: str | None = None
        self.request: tuple[str, int] | None = None
        self.deadline = 0
        self.ever_assigned = False
        self.seen: set[tuple[str, int]] = set()
        self.last_progress: Position | None = None

    def rejected(self, proposal: Proposal) -> None:
        """송신에 실패한 공고·배정은 자신의 유효 임무로 남지 않는다."""
        if proposal.kind in ("REQUEST", "ASSIGN"):
            self.request = None
            self.leader = None
            self.assignee = None
            self.assignment = None
            if proposal.kind == "ASSIGN":
                self.ever_assigned = False

    def update(self, view: PolicyInput) -> Proposal | None:
        # Physical progress renews the local lease without a privileged liveness check.
        if self.assignment and view.partner and view.cargo != self.last_progress:
            self.deadline = view.tick + self.lease_ticks
            self.last_progress = view.cargo
        if self.assignment and view.tick >= self.deadline:
            self.assignment = None
            self.assignee = None
            self.leader = None
            self.request = None
        if view.messages_left == 0:
            self.request = None
            self.leader = None
            self.assignee = None
            self.assignment = None
            return None

        assignments = [
            m
            for m in view.board
            if m.kind == "ASSIGN"
            and m.request is not None
            and (m.sender, m.sequence) not in self.seen
        ]
        for m in sorted(assignments, key=lambda m: (m.observed_tick, m.sender, m.sequence)):
            self.seen.add((m.sender, m.sequence))
            if self.ever_assigned and not self.reassign:
                continue
            if self.assignment is not None:
                continue
            self.leader = m.sender
            self.assignee = str(m.target)
            self.assignment = "SUPPORT" if m.target == view.agent_id else "SCOUT"
            self.request = m.request
            self.deadline = m.sent_tick + self.lease_ticks
            self.ever_assigned = True
        if self.assignment is not None:
            return None
        if self.ever_assigned and not self.reassign:
            return None

        requests = [m for m in view.board if m.kind == "REQUEST" and isinstance(m.target, Position)]
        candidates = [(m.sender, m.sequence) for m in requests]
        if self.request and self.request[0] == view.agent_id:
            candidates.append(self.request)
        if not candidates:
            self.request = None
            self.leader = None
        chosen = min(candidates, default=None)
        if chosen is not None and chosen[0] != view.agent_id:
            self.request = chosen
            self.leader = chosen[0]
            message = next(m for m in requests if (m.sender, m.sequence) == chosen)
            if chosen not in self.seen:
                self.seen.add(chosen)
                assert isinstance(message.target, Position)
                return Proposal(
                    view.agent_id,
                    view.tick,
                    "BID",
                    view.tick,
                    message.target,
                    bid_cost(view, message.target),
                )
            return None

        if self.request and self.request[0] == view.agent_id:
            if view.tick < self.request[1] + self.bid_ticks:
                return None
            bids = [
                m
                for m in view.board
                if m.kind == "BID" and m.request == self.request and m.bid is not None
            ]
            if bids:
                winner = min(bids, key=lambda m: (m.bid if m.bid is not None else 0, m.sender))
                self.assignment = "LEAD"
                self.leader = view.agent_id
                self.assignee = winner.sender
                self.ever_assigned = True
                self.deadline = view.tick + self.lease_ticks
                return Proposal(view.agent_id, view.tick, "ASSIGN", view.tick, winner.sender)
            self.request = None
            return None

        # Lowest visible candidate announces. Hidden concurrent announcements converge
        # on the same requester order once their broadcasts arrive.
        if view.cargo is not None:
            eligible = [
                view.agent_id,
                *(
                    p.agent_id
                    for p in view.peers
                    if abs(p.position.x - view.cargo.x) + abs(p.position.y - view.cargo.y)
                    <= view.vision_radius
                ),
            ]
            if view.agent_id == min(eligible):
                self.request = (view.agent_id, view.tick)
                self.leader = view.agent_id
                return Proposal(view.agent_id, view.tick, "REQUEST", view.tick, view.cargo)
        return None
