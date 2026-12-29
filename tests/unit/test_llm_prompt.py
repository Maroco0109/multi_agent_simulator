from dataclasses import replace

import pytest

from mas_sandbox.core.cooperation import PolicyInput, ReceivedMessage
from mas_sandbox.core.models import Position, TileType
from mas_sandbox.core.observation import AgentView, TileView
from mas_sandbox.policies.llm_prompt import PromptTooLong, build_prompt


@pytest.fixture
def view() -> PolicyInput:
    return PolicyInput(
        tick=5,
        agent_id="A",
        position=Position(80, 90),
        energy=20,
        tiles=(TileView(Position(81, 90), TileType.WALL),),
        peers=(AgentView("B", Position(80, 91)),),
        supplies=(Position(79, 90),),
        cargo=None,
        partner=None,
        memory=(
            TileView(Position(82, 90), TileType.EXIT),
            TileView(Position(80, 94), TileType.WALL),
        ),
        inbox=(ReceivedMessage("C", 777, "DISCOVERY", 2, 3, 4, 8, Position(83, 90)),),
        role_rule="AUTONOMOUS",
        assignment=None,
        messages_left=10,
        choices=("EXPLORE", "SUPPLY"),
    )


def test_relative_observation_and_message_metadata(view):
    menu = {3: view.supplies[0], 0: None}
    prompt = build_prompt(view, menu, "supply")
    assert prompt.labels == (0, 3)
    assert "3:SUPPLY@-1,0" in prompt.text
    assert "B@0,1" in prompt.text
    assert "C DISCOVERY CARGO 3,0 ttl=3" in prompt.text
    assert "777" not in prompt.text
    assert "80,90" not in prompt.text
    assert len(prompt.text.encode()) <= 512


def test_message_ids_and_input_order_do_not_affect_prompt(view):
    invisible_changes = replace(
        view,
        memory=tuple(reversed(view.memory)),
        inbox=(replace(view.inbox[0], sequence=123, request=("C", 456)),),
    )
    left = build_prompt(view, {3: view.supplies[0], 0: None}, "supply")
    right = build_prompt(invisible_changes, {0: None, 3: view.supplies[0]}, "supply")
    assert left == right


def test_budget_trims_farthest_memory_only(view):
    menu = {0: None, 3: view.supplies[0]}
    baseline = build_prompt(replace(view, memory=()), menu, "supply", len)
    overhead = 512 - len(baseline.text) - 6

    def counter(text):
        return len(text) + overhead

    prompt = build_prompt(view, menu, "supply", counter)
    assert counter(prompt.text) <= 512
    assert "2,0:E" in prompt.text
    assert "0,4:#" not in prompt.text
    assert prompt.labels == baseline.labels
    with pytest.raises(PromptTooLong, match="prompt too long"):
        build_prompt(view, menu, "supply", lambda _: 513)


def test_three_discovery_messages_fit_default_budget(view):
    messages = tuple(
        replace(view.inbox[0], sender=sender, subject="EXIT", target=Position(85, 91))
        for sender in "ABC"
    )
    prompt = build_prompt(
        replace(view, inbox=messages),
        {0: None, 1: Position(83, 90), 2: Position(83, 90), 3: view.supplies[0]},
        "cargo",
    )
    assert prompt.labels == (0, 1, 2, 3)
    assert len(prompt.text.encode()) <= 512
    assert all(f"{sender} DISCOVERY EXIT" in prompt.text for sender in "ABC")


def test_repeated_reports_share_text_but_keep_each_expiry(view):
    report = view.inbox[0]
    reports = tuple(replace(report, expires_tick=tick) for tick in range(11, 5, -1))
    prompt = build_prompt(
        replace(view, inbox=reports), {0: None, 3: view.supplies[0]}, "low_energy"
    )
    assert "C DISCOVERY CARGO 3,0 ttl=1,2,3,4,5,6" in prompt.text
    assert prompt.text.count("DISCOVERY") == 1
