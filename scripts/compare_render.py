"""Shared 1280x720 drawing code for the interactive viewer and demo."""

from functools import lru_cache

import pygame as pg

from mas_sandbox.core.models import AgentStatus, Position, ResourceType, TileType

BG = "#0a121e"
PANEL = "#121f30"
TEXT = "#f1f6ff"
SUB = "#a2b6ce"
MINT = "#55e5be"
RED = "#ff806e"
GOLD = "#ffd166"
COLORS = ("#74c6ff", "#ffa781", "#d6a4ff")
NAMES = {
    "planner": "Planner",
    "greedy": "Greedy",
    "utility": "Utility",
    "fm": "Baseline FM",
    "failure": "Failure-guided FM",
    "evolution": "Evolution",
    "search": "Random search",
    "revision": "LLM revision",
    "goal": "LLM goals",
    "ppo": "PPO",
}


@lru_cache(maxsize=32)
def font(size):
    return pg.font.Font(None, size)


def text(surface, message, x, y, size=22, color=TEXT, anchor="midleft"):
    face = font(size)
    image = face.render(str(message), True, color)
    surface.blit(image, image.get_rect(**{anchor: (x, y)}))


def marker(surface, point, kind):
    x, y = point
    if kind == "loot":
        pg.draw.polygon(surface, GOLD, [(x, y - 7), (x + 6, y), (x, y + 7), (x - 6, y)])
    elif kind == "supply":
        pg.draw.rect(surface, "#60b8ff", (x - 6, y - 2, 13, 5))
        pg.draw.rect(surface, "#60b8ff", (x - 2, y - 6, 5, 13))
    else:
        pg.draw.rect(surface, MINT, (x - 9, y - 9, 19, 19), border_radius=4)
        text(surface, "E", x, y + 1, 21, BG, "center")


class Renderer:
    def draw(self, surface, pair, tick, selected, paths, vision, footer):
        surface.fill(BG)
        text(surface, "MAS", 26, 32, 34, MINT)
        text(surface, "/   POLICY REPLAY", 99, 32, 23, SUB)
        text(
            surface,
            f"{pair[0].scenario.upper()}    /    SEED {pair[0].seed}",
            640,
            32,
            23,
            TEXT,
            "center",
        )
        for x, kind in ((938, "loot"), (1020, "supply"), (1128, "exit")):
            marker(surface, (x, 32), kind)
            text(surface, kind.upper(), x + 17, 33, 19, SUB)
        for side, replay in enumerate(pair):
            self.panel(surface, 24 + 624 * side, replay, tick, selected, paths, vision, side)
        end = max(len(r.frames) - 1 for r in pair)
        pg.draw.rect(surface, "#30425b", (24, 643, 1232, 5))
        pg.draw.rect(surface, MINT, (24, 643, round(1232 * tick / end), 5))
        for replay in pair:
            for i, frame in enumerate(replay.frames):
                if frame.failures:
                    pg.draw.circle(surface, RED, (24 + round(1232 * i / end), 645), 6)
        pg.draw.circle(surface, TEXT, (24 + round(1232 * tick / end), 645), 5)
        if footer:
            size = 21
            while size > 12 and font(size).size(footer)[0] > 1230:
                size -= 1
            text(surface, footer, 640, 684, size, SUB, "center")

    def panel(self, s, x, replay, tick, selected, paths, vision, side):
        frame = replay.frames[min(tick, len(replay.frames) - 1)]
        state = frame.state
        accent = (COLORS[0], MINT)[side]
        pg.draw.rect(s, PANEL, (x, 63, 608, 558), border_radius=14)
        name, _, seed = replay.label.partition(":")
        text(s, "AB"[side], x + 18, 99, 30, accent)
        text(s, NAMES[name], x + 50, 98, 32)
        if seed:
            text(s, f"TRAIN {seed}", x + 300, 99, 18, SUB)
        text(s, f"{frame.score}", x + 523, 98, 46, accent, "midright")
        text(s, "/ 180", x + 532, 100, 22, SUB)
        self.board(s, x + 16, 132, replay, frame, selected, paths, vision)
        u = x + 470
        text(s, f"TICK   {state.tick:03}", u, 146, 23, SUB)
        finished = state.tick == len(replay.frames) - 1
        text(s, "FINISHED" if finished else "IN PLAY", u, 173, 20, accent)
        for i, a in enumerate(state.agents):
            y = 200 + 103 * i
            c = COLORS[i]
            pg.draw.rect(
                s, "#1b3047" if i == selected else BG, (u - 2, y, 126, 94), border_radius=7
            )
            if i == selected:
                pg.draw.rect(s, c, (u - 2, y, 126, 94), 1, border_radius=7)
            text(s, f"AGENT  {i + 1}", u + 8, y + 18, 18, c)
            text(s, f"Loot   {a.inventory}", u + 8, y + 44, 21)
            if a.status is AgentStatus.ACTIVE:
                text(s, f"Energy  {a.energy}", u + 8, y + 67, 18, SUB)
                pg.draw.rect(s, "#33465e", (u + 8, y + 79, 105, 5))
                pg.draw.rect(s, RED if a.energy <= 20 else c, (u + 8, y + 79, a.energy, 5))
            else:
                won = a.status is AgentStatus.EXTRACTED
                text(
                    s, "ESCAPED" if won else a.status.name, u + 8, y + 70, 18, MINT if won else RED
                )
        count = sum(a.status is AgentStatus.EXTRACTED for a in state.agents)
        text(s, "ESCAPED", u + 1, 527, 18, SUB)
        text(s, f"{count} / 3", u + 1, 557, 34, accent)
        failures = [
            (i, k) for i, f in enumerate(replay.frames[: state.tick + 1]) for k in f.failures
        ]
        if failures:
            i, k = failures[-1]
            a = state.agent(k)
            cause = "Energy depleted" if a.status is AgentStatus.EXHAUSTED else "Time limit"
            msg = f"T{i}    Agent {int(k[-2:])}   /   {cause}   /   {a.inventory} loot lost"
            text(s, msg, x + 17, 597, 21, RED)
        else:
            text(
                s,
                f"Agent {selected + 1}    /    Vision {'on' if vision else 'off'}    /    "
                f"Paths {'on' if paths else 'off'}",
                x + 17,
                597,
                20,
                SUB,
            )

    def board(self, s, x, y, replay, frame, selected, paths, vision):
        def center(p):
            return x + 22 * p.x + 11, y + 22 * p.y + 11

        state = frame.state
        visible = frame.vision.get(state.agents[selected].agent_id, ()) if vision else ()
        pg.draw.rect(s, "#223348", (x, y, 440, 440))
        for j, row in enumerate(frame.spec.grid.tiles):
            for i, tile in enumerate(row):
                p = Position(i, j)
                color = "#405673" if p in visible else "#182739"
                if tile is TileType.WALL:
                    color = "#61748b"
                pg.draw.rect(s, color, (x + i * 22, y + j * 22, 21, 21))
                if tile is TileType.EXIT:
                    marker(s, center(p), "exit")
        if paths:
            for i, c in enumerate(COLORS):
                points = [
                    center(f.state.agents[i].position) for f in replay.frames[: state.tick + 1]
                ]
                if len(points) > 1:
                    shade = pg.Color(c).lerp(pg.Color(BG), 0.18 if i == selected else 0.45)
                    pg.draw.lines(s, shade, False, points, 4 if i == selected else 2)
        for p, r in state.resources.items():
            marker(s, center(p), "loot" if r.type is ResourceType.LOOT else "supply")
        for i, a in enumerate(state.agents):
            cx, cy = center(a.position)
            if a.status is AgentStatus.EXTRACTED:
                marker(s, (cx, cy), "exit")
            elif a.status is AgentStatus.ACTIVE:
                pg.draw.circle(s, TEXT if i == selected else BG, (cx, cy), 12)
                pg.draw.circle(s, COLORS[i], (cx, cy), 10)
                text(s, i + 1, cx, cy + 1, 20, BG, "center")
            else:
                pg.draw.circle(s, BG, (cx, cy), 10)
                for direction in (-1, 1):
                    pg.draw.line(
                        s, RED, (cx - 6, cy - 6 * direction), (cx + 6, cy + 6 * direction), 3
                    )
