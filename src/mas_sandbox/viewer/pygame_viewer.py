"""Pygame 렌더러와 키 입력(F11, PLAN §12.1, DD-28).

`ViewerController`의 현재 프레임을 그리고 키를 컨트롤러 명령으로 바꿀 뿐 규칙은 구현하지 않는다.
시야는 프레임의 관측(`Vision.cells`)을 그대로 칠한다(시야 계산을 여기서 다시 하지 않는다).

배치: 왼쪽 격자, 오른쪽 Tick·시드·상태와 Agent 목록·선택 Agent 정보·최근 이벤트, 아래 조작 안내.
화면 글자는 ASCII만 쓴다. Pygame 기본 글꼴에 한글이 없어서, 기록에서 온 ASCII 밖 글자는
`\\uXXXX`로 보여 준다.

`SDL_VIDEODRIVER=dummy`면 창 없이 그린다(테스트, T-F11-05).
"""

from __future__ import annotations

import os
from collections.abc import Mapping

os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")  # import할 때 찍는 안내 문구를 끈다.

import pygame  # noqa: E402  (안내 문구 설정 뒤에 import한다)

from mas_sandbox.core.models import AgentStatus, Position, ResourceType, TileType  # noqa: E402
from mas_sandbox.viewer.controller import ViewerController, Vision, action_text  # noqa: E402

PANEL_WIDTH = 360
BAR_HEIGHT = 40
MIN_HEIGHT = 640
EVENT_LINES = 10
FPS = 60

Color = tuple[int, int, int]

BACKGROUND: Color = (24, 26, 30)
PANEL: Color = (32, 35, 41)
TEXT: Color = (225, 228, 232)
MUTED: Color = (150, 156, 166)
ACCENT: Color = (250, 220, 120)
TILE_COLORS: Mapping[TileType, Color] = {
    TileType.EMPTY: (70, 74, 82),
    TileType.WALL: (30, 30, 36),
    TileType.EXIT: (40, 120, 72),
}
GRID_LINE: Color = (58, 62, 70)
SUPPLY: Color = (80, 170, 240)
LOOT: Color = (240, 200, 60)
AGENT_COLORS: tuple[Color, ...] = (
    (235, 90, 90),
    (90, 150, 240),
    (100, 200, 100),
    (240, 160, 50),
    (180, 100, 220),
    (50, 200, 200),
    (230, 110, 180),
    (170, 170, 70),
    (160, 160, 160),
)
VISION_FILL = (255, 255, 170, 40)
VISION_EDGE: Color = (255, 240, 150)
HIDDEN_FILL = (0, 0, 0, 190)

KEY_HELP = "Space play/pause | Right step | +/- speed | R reset | 1-9/Tab agent | V view | Esc quit"


def ascii_text(value: object) -> str:
    """화면에 쓸 수 있는 ASCII 문자열(기본 글꼴에 없는 글자는 `\\uXXXX`)."""
    return str(value).encode("ascii", "backslashreplace").decode("ascii")


def _agent_number(agent_id: str, agent_ids: tuple[str, ...]) -> int:
    return agent_ids.index(agent_id) + 1


class PygameViewer:
    """창 하나와 그리기. `run()`이 이벤트 루프이고, 테스트는 `frame_once()`를 직접 부른다.

    만들 때 `pygame.display`와 `pygame.font`만 초기화하고(소리·조이스틱은 쓰지 않는다) `close()`에서
    끝낸다. `with`로 써도 된다.
    """

    def __init__(self, controller: ViewerController) -> None:
        self.controller = controller
        spec = controller.frame.spec
        width, height = spec.grid.width, spec.grid.height
        self.cell = max(12, min(32, 640 // max(width, height)))
        self.map_width = width * self.cell
        self.map_height = height * self.cell
        body = max(self.map_height, MIN_HEIGHT)
        pygame.display.init()
        try:
            pygame.font.init()
            self.screen = pygame.display.set_mode((self.map_width + PANEL_WIDTH, body + BAR_HEIGHT))
            info = controller.source.info
            pygame.display.set_caption(f"MAS Sandbox viewer - {info.mode} {ascii_text(info.name)}")
            self.font = pygame.font.Font(None, 22)
            self.small = pygame.font.Font(None, 19)
            self.cell_font = pygame.font.Font(None, max(14, self.cell - 6))
        except BaseException:
            # `with`에 들어가기 전에 실패하면 `close()`가 불리지 않으므로 여기서 끝낸다.
            self.close()
            raise
        self.body_height = body
        self.clock = pygame.time.Clock()

    def __enter__(self) -> PygameViewer:
        return self

    def __exit__(self, *exc: object) -> None:
        self.close()

    def close(self) -> None:
        pygame.font.quit()
        pygame.display.quit()

    # 입력 -------------------------------------------------------------------

    def handle_key(self, key: int, unicode: str = "") -> bool:
        """키 하나를 컨트롤러 명령으로 바꾼다. `Esc`면 거짓(창을 닫는다)."""
        c = self.controller
        if key == pygame.K_ESCAPE:
            return False
        if key == pygame.K_SPACE:
            c.toggle_play()
        elif key == pygame.K_RIGHT:
            c.step()
        elif unicode == "+" or key in (pygame.K_PLUS, pygame.K_EQUALS, pygame.K_KP_PLUS):
            c.faster()
        elif unicode == "-" or key in (pygame.K_MINUS, pygame.K_KP_MINUS):
            c.slower()
        elif key == pygame.K_r:
            c.reset()
        elif key == pygame.K_TAB:
            c.select_next()
        elif key == pygame.K_v:
            c.toggle_view()
        elif key in _NUMBER_KEYS:
            c.select_index(_NUMBER_KEYS[key])
        return True

    def frame_once(self) -> bool:
        """이벤트 처리, 컨트롤러 갱신, 그리기를 한 번. 창을 닫으라는 입력이 있었으면 거짓."""
        keep = True
        for event in pygame.event.get():
            if event.type == pygame.QUIT:
                keep = False
            elif event.type == pygame.KEYDOWN:
                keep = self.handle_key(event.key, event.unicode) and keep
        self.controller.update()
        self.draw()
        pygame.display.flip()
        return keep

    def run(self, fps: int = FPS) -> None:
        """창을 닫을 때까지 돈다. 그리기 빈도(`fps`)는 Tick 진행 속도와 무관하다."""
        while self.frame_once():
            self.clock.tick(fps)

    # 그리기 -----------------------------------------------------------------

    def draw(self) -> None:
        self.screen.fill(BACKGROUND)
        self._draw_map()
        self._draw_panel()
        self._draw_bar()

    def _rect(self, p: Position) -> pygame.Rect:
        return pygame.Rect(p.x * self.cell, p.y * self.cell, self.cell, self.cell)

    def _label(self, text: str, center: tuple[int, int], color: Color) -> None:
        image = self.cell_font.render(text, True, color)
        self.screen.blit(image, image.get_rect(center=center))

    def _draw_map(self) -> None:
        c = self.controller
        frame = c.frame
        vision = c.vision()
        observing = c.observation_view and vision is not None
        grid = frame.spec.grid
        for y, row in enumerate(grid.tiles):
            for x, tile in enumerate(row):
                rect = self._rect(Position(x, y))
                pygame.draw.rect(self.screen, TILE_COLORS[tile], rect)
                pygame.draw.rect(self.screen, GRID_LINE, rect, 1)
                if tile is TileType.EXIT:
                    self._label("E", rect.center, (200, 255, 210))

        if observing:
            assert vision is not None
            resources = dict(vision.resources)
            agents = {**vision.agents, vision.agent_id: vision.position}
            inactive: set[str] = set()
        else:
            resources = dict(frame.state.resources)
            agents = {a.agent_id: a.position for a in frame.state.agents}
            inactive = {
                a.agent_id for a in frame.state.agents if a.status is not AgentStatus.ACTIVE
            }

        for position, resource in resources.items():
            self._draw_resource(position, resource.type, resource.amount)

        # 관측 모드는 이 Tick에 결정하며 받은 관측(Tick 시작 위치가 중심)을 그린다. 전체 보기는
        # 이 상태로 만든 다음 Tick 관측을 칠해 마름모 중심이 그려진 Agent 위치와 맞는다. 다음
        # 관측은 지금 ACTIVE인 Agent에만 있어 소진·탈출한 Agent의 낡은 시야가 남지 않는다.
        if observing:
            assert vision is not None
            self._draw_vision(vision, hide_rest=True)
        elif (upcoming := c.next_vision()) is not None:
            self._draw_vision(upcoming, hide_rest=False)

        for agent_id, position in agents.items():
            self._draw_agent(agent_id, position, agent_id in inactive, agent_id == c.selected)

    def _draw_resource(self, position: Position, kind: ResourceType, amount: int) -> None:
        rect = self._rect(position)
        r = self.cell // 2 - 4
        cx, cy = rect.center
        if kind is ResourceType.SUPPLY:
            pygame.draw.circle(self.screen, SUPPLY, rect.center, r)
            self._label("S", rect.center, (10, 30, 60))
        else:
            points = [(cx, cy - r), (cx + r, cy), (cx, cy + r), (cx - r, cy)]
            pygame.draw.polygon(self.screen, LOOT, points)
            self._label("L", rect.center, (70, 50, 0))
        if amount > 1:
            image = self.small.render(str(amount), True, TEXT)
            self.screen.blit(image, image.get_rect(bottomright=rect.bottomright))

    def _draw_vision(self, vision: Vision, *, hide_rest: bool) -> None:
        """관측의 보이는 칸을 칠하고 경계를 긋는다. `hide_rest`면 나머지 칸을 어둡게 덮는다."""
        overlay = pygame.Surface((self.map_width, self.map_height), pygame.SRCALPHA)
        grid = self.controller.frame.spec.grid
        for y in range(grid.height):
            for x in range(grid.width):
                p = Position(x, y)
                if p in vision.cells:
                    overlay.fill(VISION_FILL, self._rect(p))
                elif hide_rest:
                    overlay.fill(HIDDEN_FILL, self._rect(p))
        self.screen.blit(overlay, (0, 0))
        for p in vision.cells:
            rect = self._rect(p)
            for neighbour, start, end in (
                (Position(p.x, p.y - 1), rect.topleft, rect.topright),
                (Position(p.x + 1, p.y), rect.topright, rect.bottomright),
                (Position(p.x, p.y + 1), rect.bottomleft, rect.bottomright),
                (Position(p.x - 1, p.y), rect.topleft, rect.bottomleft),
            ):
                if neighbour not in vision.cells:
                    pygame.draw.line(self.screen, VISION_EDGE, start, end, 2)

    def _draw_agent(
        self, agent_id: str, position: Position, inactive: bool, selected: bool
    ) -> None:
        ids = self.controller.agent_ids
        number = _agent_number(agent_id, ids) if agent_id in ids else 0
        color = AGENT_COLORS[(number - 1) % len(AGENT_COLORS)]
        rect = self._rect(position)
        r = self.cell // 2 - 3
        if inactive:
            pygame.draw.circle(self.screen, color, rect.center, r, 2)
            self._label(str(number), rect.center, color)
        else:
            pygame.draw.circle(self.screen, color, rect.center, r)
            self._label(str(number), rect.center, (15, 15, 20))
        if selected:
            pygame.draw.circle(self.screen, (255, 255, 255), rect.center, r + 3, 2)

    def _text(self, text: str, x: int, y: int, *, color: Color = TEXT, small: bool = False) -> int:
        """한 줄을 쓰고 다음 줄의 y를 돌려준다. 패널 너비를 넘으면 자른다."""
        font = self.small if small else self.font
        line = ascii_text(text)[:120]
        limit = self.screen.get_width() - x - 10
        while len(line) > 1 and font.size(line)[0] > limit:
            line = line[:-2] + "~"
        self.screen.blit(font.render(line, True, color), (x, y))
        return y + font.get_linesize() + 1

    def _status(self) -> str:
        c = self.controller
        frame = c.frame
        if c.ended:
            if frame.done:
                return f"ENDED: {frame.termination_reason}"
            return "END OF RECORD (episode not finished)"
        return "PLAYING" if c.playing else "PAUSED"

    def _draw_panel(self) -> None:
        c = self.controller
        frame = c.frame
        info = c.source.info
        left = self.map_width
        pygame.draw.rect(self.screen, PANEL, (left, 0, PANEL_WIDTH, self.body_height))
        x = left + 12
        y = 10
        y = self._text(f"{info.mode.upper()}  {info.name}", x, y, color=ACCENT)
        seed = "-" if info.seed is None else str(info.seed)
        max_ticks = frame.spec.rules.max_ticks
        y = self._text(f"Tick {frame.tick}/{max_ticks}   Seed {seed}   Speed x{c.speed}", x, y)
        y = self._text(self._status(), x, y)
        y = self._text(f"Checksum {frame.checksum[:16]}", x, y, color=MUTED, small=True)
        y += 6

        max_energy = frame.spec.rules.max_energy
        for number, agent in enumerate(frame.state.agents, 1):
            mark = ">" if agent.agent_id == c.selected else " "
            policy = info.policies.get(agent.agent_id, "?")
            color = AGENT_COLORS[(number - 1) % len(AGENT_COLORS)]
            y = self._text(
                f"{mark}{number} {agent.agent_id} {policy:<7} {agent.status.name:<9} "
                f"E{agent.energy:>3} I{agent.inventory}",
                x,
                y,
                color=color,
                small=True,
            )
        y += 6

        agent = frame.state.agent(c.selected)
        number = _agent_number(c.selected, c.agent_ids)
        policy = info.policies.get(c.selected, "?")
        y = self._text(f"Agent {number}: {c.selected} ({policy})", x, y, color=ACCENT)
        y = self._text(
            f"Status {agent.status.name}   Pos ({agent.position.x}, {agent.position.y})", x, y
        )
        y = self._text(f"Energy {agent.energy}/{max_energy}   Inventory {agent.inventory}", x, y)
        last = c.last_records.get(c.selected)
        if last is None:
            y = self._text("Last action -", x, y)
        else:
            tick, record = last
            submitted = action_text(record.get("submitted_action"))
            applied = action_text(record.get("applied_action"))
            y = self._text(f"Last action (t{tick}) {submitted} -> {applied}", x, y)
            y = self._text(f"Outcome {record.get('outcome')}", x, y)
            fallback = record.get("fallback")
            if isinstance(fallback, Mapping):
                y = self._text(f"Fallback {fallback.get('reason')}", x, y, color=(240, 120, 120))
            reason = record.get("reason_summary")
            if reason is not None:
                y = self._text(f"Reason {reason}", x, y, color=MUTED, small=True)
        y = self._text(self._view_text(), x, y, color=MUTED, small=True)
        y += 6

        y = self._text("Recent events", x, y, color=ACCENT)
        for line in list(c.log)[-EVENT_LINES:]:
            if y > self.body_height - 20:
                break
            y = self._text(line, x, y, small=True)

    def _view_text(self) -> str:
        c = self.controller
        vision = c.vision()
        if c.observation_view and vision is not None:
            # 관측은 Tick 시작 시점이라 위 Pos·Energy(Tick 뒤 상태)와 다를 수 있어 관측 위치를
            # 같이 쓴다.
            at = vision.position
            text = f"View OBSERVATION | t{vision.tick} obs at ({at.x}, {at.y})"
        else:
            vision = c.next_vision()
            if vision is None:
                return "View WORLD (no vision)"
            # 전체 보기의 시야는 지금 위치(위 Pos)에서 다음 Tick에 받을 관측이다.
            text = f"View WORLD | vision for t{vision.tick}"
        if c.source.info.mode == "replay":  # Live 관측은 늘 Runner가 만든 것이다.
            text += " (recorded)" if vision.recorded else " (recomputed)"
        return text

    def _draw_bar(self) -> None:
        top = self.body_height
        pygame.draw.rect(self.screen, (18, 20, 24), (0, top, self.screen.get_width(), BAR_HEIGHT))
        self._text(KEY_HELP, 12, top + 12, color=MUTED, small=True)


_NUMBER_KEYS: Mapping[int, int] = {
    **{getattr(pygame, f"K_{n}"): n - 1 for n in range(1, 10)},
    **{getattr(pygame, f"K_KP{n}"): n - 1 for n in range(1, 10)},
}
"""`1`~`9`(키패드 포함) → Agent 순번(0부터)."""


def run_viewer(controller: ViewerController) -> None:
    """창을 열어 닫힐 때까지 보여 준다. 예외가 나도 창을 닫고 다시 던진다."""
    with PygameViewer(controller) as viewer:
        viewer.run()
