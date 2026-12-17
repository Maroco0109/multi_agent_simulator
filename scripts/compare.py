"""Play two recorded policies together with shared time and inspection controls."""

import argparse
from dataclasses import dataclass
from pathlib import Path

HELP = (
    "Space play | Arrows | +/- speed | R reset | P paths | V vision | 1-3 agent | F failure | Esc"
)


@dataclass
class Controls:
    end: int
    failures: tuple[int, ...] = ()
    tick: int = 0
    playing: bool = False
    speed: int = 10
    selected: int = 0
    paths: bool = True
    vision: bool = True
    credit: float = 0.0

    def command(self, key: str) -> bool:
        if key == "escape":
            return False
        if key == "space":
            self.playing = not self.playing and self.tick < self.end
        elif key in ("right", "left"):
            self.tick = max(0, min(self.end, self.tick + (1 if key == "right" else -1)))
            self.playing = False
        elif key == "r":
            self.tick = 0
            self.playing = False
        elif key in ("+", "="):
            self.speed = min(120, self.speed * 2)
        elif key == "-":
            self.speed = max(1, self.speed // 2)
        elif key == "p":
            self.paths = not self.paths
        elif key == "v":
            self.vision = not self.vision
        elif key in ("1", "2", "3"):
            self.selected = int(key) - 1
        elif key == "f":
            self.tick = next((t for t in self.failures if t > self.tick), self.tick)
            self.playing = False
        self.credit = 0.0
        return True

    def update(self, seconds: float) -> None:
        if not self.playing:
            return
        self.credit += max(0, seconds) * self.speed
        steps = int(self.credit)
        self.credit -= steps
        self.tick = min(self.end, self.tick + steps)
        if self.tick == self.end:
            self.playing = False
            self.credit = 0.0


def fitted_size(width: int, height: int) -> tuple[int, int]:
    scale = min(max(1, width) / 1280, max(1, height) / 720)
    return max(1, int(1280 * scale)), max(1, int(720 * scale))


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--path", type=Path, default=Path("docs/demo/actions.jsonl"))
    parser.add_argument("--seed", type=int, default=9000)
    parser.add_argument("--left", default="fm")
    parser.add_argument("--right", default="failure:22")
    args = parser.parse_args()

    from compare_render import Renderer, font

    from mas_sandbox.viewer.comparison import load_pair
    from mas_sandbox.viewer.pygame_viewer import pygame

    pair = load_pair(args.path, args.seed, args.left, args.right)
    failures = tuple(
        sorted({i for replay in pair for i, f in enumerate(replay.frames) if f.failures})
    )
    controls = Controls(max(len(r.frames) for r in pair) - 1, failures)
    pygame.display.init()
    pygame.font.init()
    try:
        window = pygame.display.set_mode((1280, 720), pygame.RESIZABLE)
        pygame.display.set_caption("MAS Sandbox | Policy comparison")
        surface = pygame.Surface((1280, 720))
        renderer = Renderer()
        clock = pygame.time.Clock()
        running = True
        while running:
            elapsed = clock.tick(60) / 1000
            for event in pygame.event.get():
                if event.type == pygame.QUIT:
                    running = False
                elif event.type == pygame.KEYDOWN:
                    key = (
                        event.unicode
                        if event.unicode in "+-=123" and event.unicode
                        else pygame.key.name(event.key)
                    )
                    running = controls.command(key) and running
            controls.update(elapsed)
            footer = f"{'PLAY' if controls.playing else 'PAUSE'} {controls.speed} tick/s | {HELP}"
            renderer.draw(
                surface,
                pair,
                controls.tick,
                controls.selected,
                controls.paths,
                controls.vision,
                footer,
            )
            window.fill((10, 15, 23))
            size = fitted_size(*window.get_size())
            view = pygame.transform.smoothscale(surface, size)
            window.blit(
                view, ((window.get_width() - size[0]) // 2, (window.get_height() - size[1]) // 2)
            )
            pygame.display.flip()
    finally:
        font.cache_clear()
        pygame.font.quit()
        pygame.display.quit()


if __name__ == "__main__":
    main()
