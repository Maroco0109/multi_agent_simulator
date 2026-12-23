"""CO-05 기록 프레임 표시. 선택 시야는 해당 좌석의 판단 직전 입력만 사용한다."""

import os
from collections.abc import Sequence

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")
import pygame  # noqa: E402

from mas_sandbox.core.models import Direction, Position, TileType  # noqa: E402
from mas_sandbox.core.transport import TransportSpec  # noqa: E402
from mas_sandbox.runner.cooperation import CooperationFrame  # noqa: E402

SIZE = (1100, 720)
COLORS = {"A": (99, 193, 255), "B": (255, 177, 102), "C": (181, 145, 255)}
TILES = {TileType.EMPTY: (37, 49, 64), TileType.WALL: (18, 25, 35), TileType.EXIT: (37, 107, 88)}


def render(
    surface: pygame.Surface,
    spec: TransportSpec,
    frame: CooperationFrame,
    selected: str | None = None,
) -> None:
    pygame.font.init()
    surface.fill((12, 18, 27))
    font = pygame.font.Font(None, 23)
    title = pygame.font.Font(None, 34)

    def text(value: str, x: int, y: int, large: bool = False) -> None:
        surface.blit((title if large else font).render(value, True, (220, 232, 242)), (x, y))

    text("COOPERATION / REPLAY", 24, 20, True)
    text("Space play/pause   Left/Right tick   Home/End   0 all   1/2/3 agent   Esc exit", 24, 680)
    view = frame.views.get(selected) if selected else None
    if selected and view is None:
        text(f"{selected} / no observation at this step", 24, 100)
        return
    # Dimensions are public. No other spec/state fields enter the selected branch.
    cell = max(1, min(600 // spec.grid.width, 550 // spec.grid.height))
    ox, oy = 24, 100

    def center(p: Position) -> tuple[int, int]:
        return ox + p.x * cell + cell // 2, oy + p.y * cell + cell // 2

    if view is not None:
        tiles = {t.position: t.tile for t in (*view.memory, *view.tiles)}
        agents = {p.agent_id: p.position for p in view.peers}
        agents[view.agent_id] = view.position
        cargo, supplies, tick = view.cargo, view.supplies, view.tick
        messages = view.inbox
        pair = (view.agent_id, view.partner) if view.partner else None
        text(f"{selected} / BEFORE ACTION / tick {tick}", 24, 67)
    else:
        tiles = {
            Position(x, y): t for y, row in enumerate(spec.grid.tiles) for x, t in enumerate(row)
        }
        agents = {a.agent_id: a.position for a in frame.state.agents}
        cargo, supplies, tick = frame.state.cargo, frame.state.supplies, frame.state.tick
        pair = frame.state.pair
        if frame.result is None:
            # Withdrawal ended the turn before actions. Radio still holds the previous tick.
            messages = ()
            text(f"ALL / DEPARTURE / tick {tick + 1}", 24, 67)
        else:
            messages = frame.radio.pending
            text(f"ALL / AFTER ACTION / tick {tick}", 24, 67)
    visible = {t.position for t in view.tiles} if view else set(tiles)
    for p, tile in tiles.items():
        shade = TILES[tile] if p in visible else tuple(c * 2 // 3 for c in TILES[tile])
        pygame.draw.rect(surface, shade, (ox + p.x * cell, oy + p.y * cell, cell - 1, cell - 1))
        if tile == TileType.EXIT:
            text("E", center(p)[0] - 5, center(p)[1] - 7)
    for p in supplies:
        pygame.draw.circle(surface, (70, 214, 193), center(p), max(2, cell // 7))
    if pair and all(name in agents for name in pair):
        pygame.draw.line(
            surface, (245, 207, 108), center(agents[pair[0]]), center(agents[pair[1]]), 4
        )
    if cargo is not None:
        cx, cy = center(cargo)
        pygame.draw.rect(
            surface,
            (245, 207, 108),
            (cx - cell // 3, cy - cell // 3, 2 * cell // 3, 2 * cell // 3),
            3,
        )
    for name, p in agents.items():
        pygame.draw.circle(surface, COLORS.get(name, (180, 180, 180)), center(p), max(3, cell // 4))
        text(name, center(p)[0] - 5, center(p)[1] - 7)
    for i, (label, color) in enumerate(
        (
            ("Cargo", (245, 207, 108)),
            ("Exit", TILES[TileType.EXIT]),
            ("Supply", (70, 214, 193)),
            ("Wall", TILES[TileType.WALL]),
        )
    ):
        pygame.draw.rect(surface, color, (24 + 130 * i, 53, 14, 14))
        text(label, 46 + 130 * i, 52)
    x, y = 660, 100
    text("DECISIONS", x, y, True)
    decisions = (
        {selected: frame.decisions[selected]}
        if selected and selected in frame.decisions
        else ({} if selected else frame.decisions)
    )
    for name, decision in decisions.items():
        y += 45
        pygame.draw.rect(surface, COLORS[name], (x - 14, y, 5, 38))
        text(f"{name}   {decision.role or '-'}", x, y)
        action = (
            decision.command.name if isinstance(decision.command, Direction) else decision.command
        )
        text(f"{decision.goal} / {action}", x, y + 22)
        if decision.target is not None:
            text(f"Target {tuple(decision.target)}", x + 206, y + 22)
    y += 72
    text("RECEIVED" if selected else "SENT / NEXT TICK", x, y, True)
    if not messages:
        text("No messages", x, y + 36)
    for message in messages[-7:]:
        y += 27
        target = tuple(message.target) if isinstance(message.target, Position) else message.target
        text(f"{message.sender} #{message.sequence}   {message.kind}   {target}", x, y)
    if view:
        budget = "unlimited" if view.messages_left is None else str(view.messages_left)
        text(f"Energy {view.energy} / budget {budget}", x, 610)
        text(f"Active inbox {len(messages)} / showing last 7", x, 580)
        text(f"Partner {view.partner or '-'} / dim cells are memory", x, 642)
    else:
        if frame.result:
            blocked = ", ".join(frame.result.blocked) or "-"
            exhausted = ", ".join(frame.result.exhausted) or "-"
            text(f"Blocked {blocked} / exhausted {exhausted}", x, 550)
        text(f"Sent {frame.radio.sent_count} / received {frame.radio.received_count}", x, 580)
        text(f"Departed {', '.join(frame.departures) or '-'}", x, 610)
        text(frame.state.reason or "RUNNING", x, 642)


def play(spec: TransportSpec, frames: Sequence[CooperationFrame]) -> None:
    if not frames:
        raise ValueError("empty cooperation replay")
    pygame.init()
    try:
        surface = pygame.display.set_mode(SIZE)
        pygame.display.set_caption("Cooperation replay")
        clock = pygame.time.Clock()
        index, elapsed = 0, 0
        selected = None
        playing = False
        running = True
        while running:
            elapsed += clock.tick(30)
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    if event.key == pygame.K_ESCAPE:
                        running = False
                    elif event.key == pygame.K_SPACE:
                        playing = not playing
                        elapsed = 0
                    elif event.key in (pygame.K_LEFT, pygame.K_RIGHT):
                        index = max(
                            0,
                            min(
                                len(frames) - 1, index + (1 if event.key == pygame.K_RIGHT else -1)
                            ),
                        )
                        playing = False
                    elif event.key in (pygame.K_HOME, pygame.K_END):
                        index = 0 if event.key == pygame.K_HOME else len(frames) - 1
                        playing = False
                    elif event.key in (pygame.K_0, pygame.K_1, pygame.K_2, pygame.K_3):
                        selected = {
                            pygame.K_0: None,
                            pygame.K_1: "A",
                            pygame.K_2: "B",
                            pygame.K_3: "C",
                        }[event.key]
            if playing and elapsed >= 350:
                index = min(index + 1, len(frames) - 1)
                elapsed = 0
                playing = index < len(frames) - 1
            render(surface, spec, frames[index], selected)
            pygame.display.flip()
    finally:
        pygame.quit()
