from dataclasses import replace
from pathlib import Path
from types import MappingProxyType

import pygame

from mas_sandbox.core.communication import RadioState
from mas_sandbox.core.models import Position
from mas_sandbox.runner.cooperation import advance, make_team
from mas_sandbox.scenarios.cooperation import CooperationConfig
from mas_sandbox.scenarios.cooperation_maps import parse_world
from mas_sandbox.viewer.cooperation import SIZE, render

ROOT = Path(__file__).resolve().parents[2]


def frame():
    spec, state = parse_world((ROOT / "configs/maps/cooperation_01.txt").read_text())
    team, limits = make_team("E", CooperationConfig(), 42)
    return spec, advance(spec, state, RadioState(), team, limits)


def pixels(spec, current, seat):
    surface = pygame.Surface(SIZE)
    render(surface, spec, current, seat)
    return pygame.image.tobytes(surface, "RGB")


def test_selected_pixels_do_not_reveal_hidden_results() -> None:
    spec, current = frame()
    changed = replace(
        current,
        state=replace(current.state, cargo=Position(8, 1), agents=(), reason="DELIVERED"),
        radio=replace(current.radio, sent_bytes=999, pending=(), received_count=900),
        decisions=MappingProxyType(
            {"A": replace(current.decisions["A"], role="SECRET"), "C": current.decisions["C"]}
        ),
    )
    assert pixels(spec, current, "C") == pixels(spec, changed, "C")


def test_missing_observation_does_not_show_world() -> None:
    spec, current = frame()
    missing = replace(current, views=MappingProxyType({}))
    changed = replace(missing, state=replace(current.state, cargo=Position(8, 1)))
    assert pixels(spec, missing, "C") == pixels(spec, changed, "C")


def test_global_and_selected_are_distinct() -> None:
    spec, current = frame()
    assert pixels(spec, current, None) != pixels(spec, current, "C")


def test_pre_action_departure_does_not_repeat_previous_transmission(monkeypatch):
    spec, first = frame()
    assert first.radio.pending
    team, limits = make_team("E", CooperationConfig(), 42)
    last = advance(spec, first.state, first.radio, team, limits, departures=("A", "C"))
    assert last.result is None
    labels = []
    font = pygame.font.Font

    class Capture:
        def __init__(self, *args):
            self.original = font(*args)

        def render(self, label, *args):
            labels.append(label)
            return self.original.render(label, *args)

    monkeypatch.setattr(pygame.font, "Font", Capture)
    pixels(spec, last, None)
    assert "ALL / DEPARTURE / tick 2" in labels
    assert "No messages" in labels
    assert not any("#1 " in label for label in labels)
