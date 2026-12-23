from dataclasses import replace

from mas_sandbox.core.cooperation import PolicyInput, ReceivedMessage
from mas_sandbox.core.models import Position
from mas_sandbox.policies.cooperation_auction import Auction


def view(tick: int, name: str = "A", inbox: tuple[ReceivedMessage, ...] = ()) -> PolicyInput:
    return PolicyInput(
        tick,
        name,
        Position(2, 2),
        100,
        (),
        (),
        (),
        Position(2, 2),
        None,
        (),
        inbox,
        "AUCTION",
        None,
        20,
        ("WAIT",),
    )


def test_request_wait_and_tie_break() -> None:
    auction = Auction(3, 10, False)
    request = auction.update(view(1))
    assert request is not None and request.kind == "REQUEST"
    assert auction.update(view(2)) is None
    bids = tuple(
        ReceivedMessage(name, 2, "BID", 2, 2, 3, 12, Position(2, 2), 4, request=("A", 1))
        for name in ("C", "B")
    )
    assert auction.update(view(3, inbox=bids)) is None
    proposal = auction.update(view(4, inbox=bids))
    assert proposal is not None and proposal.kind == "ASSIGN" and proposal.target == "B"
    assert auction.assignment == "LEAD"
    assert auction.update(view(5, inbox=bids)) is None


def test_assignment_expiry_and_reassignment_flag() -> None:
    for reassign in (False, True):
        auction = Auction(3, 3, reassign)
        message = ReceivedMessage("B", 4, "ASSIGN", 4, 4, 5, 14, "A", request=("B", 1))
        assert auction.update(view(5, inbox=(message,))) is None
        assert auction.assignment == "SUPPORT"
        result = auction.update(view(8))
        assert (result is not None) == reassign
        assert auction.assignment is None
        assert auction.ever_assigned


def test_no_budget_falls_back_and_observed_progress_renews() -> None:
    auction = Auction(3, 3, True)
    message = ReceivedMessage("B", 4, "ASSIGN", 4, 4, 5, 14, "A", request=("B", 1))
    auction.update(view(5, inbox=(message,)))
    auction.update(replace(view(7), partner="B", cargo=Position(3, 2)))
    assert auction.deadline == 10 and auction.assignment == "SUPPORT"
    assert auction.update(replace(view(8), messages_left=0)) is None
    assert auction.assignment is None


def test_competing_requests_choose_one_and_do_not_rebid() -> None:
    auction = Auction(3, 10, True)
    messages = tuple(
        ReceivedMessage(name, 1, "REQUEST", 1, 1, 2, 11, Position(2, 2)) for name in ("B", "A")
    )
    proposal = auction.update(view(2, "C", messages))
    assert proposal is not None and proposal.kind == "BID"
    assert auction.request == ("A", 1)
    assert auction.update(view(3, "C", messages)) is None
    assert auction.update(view(11, "C")) is not None
    assert auction.request == ("C", 11)
