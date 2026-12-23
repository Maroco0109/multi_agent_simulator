"""Render the two CO-08 comparisons from fresh, verified Pygame replays."""

import argparse
import os
import subprocess
from pathlib import Path
from tempfile import TemporaryDirectory

os.environ.setdefault("SDL_VIDEODRIVER", "dummy")
os.environ.setdefault("SDL_AUDIODRIVER", "dummy")
os.environ.setdefault("PYGAME_HIDE_SUPPORT_PROMPT", "1")

import pygame as pg  # noqa: E402
from cooperation_demo import SEED, verified_replays  # noqa: E402

from mas_sandbox.viewer.cooperation import render  # noqa: E402

FPS = 20
SIZE = (1440, 720)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=Path("docs/demo/co08.mp4"))
    args = parser.parse_args()
    with TemporaryDirectory() as tmp:
        spec, replays = verified_replays(Path(tmp))
    pg.font.init()
    surface = pg.Surface(SIZE)
    panel = pg.Surface((1100, 720))
    title = pg.font.Font(None, 40)
    font = pg.font.Font(None, 28)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    command = [
        "ffmpeg",
        "-y",
        "-loglevel",
        "error",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "1440x720",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-an",
        "-c:v",
        "libx264",
        "-crf",
        "20",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(args.output),
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as proc:
        for groups, headline in [
            ("AB", "Information sharing helps | A no radio / B limited radio"),
            ("DE", "Reassignment can hurt | D first auction / E reassignment"),
        ]:
            last = max(len(replays[g].frames) for g in groups)
            for index in range(14 * FPS):
                tick = min(last, 1 + int(max(0, index / FPS - 1) * last / 11))
                surface.fill((12, 18, 27))
                surface.blit(title.render(headline, True, (220, 232, 242)), (28, 26))
                surface.blit(
                    font.render(
                        f"CO-08 / default seed {SEED} / shared tick {tick} / terminal states held",
                        True,
                        (99, 193, 255),
                    ),
                    (28, 80),
                )
                for column, group in enumerate(groups):
                    replay = replays[group]
                    frame = replay.frames[min(tick, len(replay.frames)) - 1]
                    render(panel, spec, frame)
                    surface.blit(
                        pg.transform.smoothscale(panel, (704, 461)), (12 + column * 716, 135)
                    )
                    label = f"{group} / tick {frame.state.tick}"
                    if tick >= len(replay.frames):
                        label += " / " + str(frame.state.reason)
                    surface.blit(
                        font.render(label, True, (245, 207, 108)), (28 + column * 716, 615)
                    )
                note = (
                    "Selected example. Normal B-A +20 percentage points / 60 pairs."
                    if groups == "AB"
                    else "A removed at tick 40. Dropout E-D -1.7 points / 60 pairs."
                )
                surface.blit(font.render(note, True, (200, 210, 222)), (28, 675))
                proc.stdin.write(pg.image.tobytes(surface, "RGB"))
    if proc.returncode:
        raise SystemExit(proc.returncode)
    print(f"Wrote {args.output} / 28s / 560 frames")


if __name__ == "__main__":
    main()
