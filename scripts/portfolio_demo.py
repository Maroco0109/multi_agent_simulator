"""Encode the Korean 30-second portfolio reel from the bundled ADV-08 traces."""

import argparse
import csv
import subprocess
from functools import lru_cache
from pathlib import Path
from statistics import mean

import pygame as pg
from compare_render import BG, COLORS, MINT, PANEL, SUB, TEXT, Renderer, text

from mas_sandbox.viewer.comparison import load_pair

FPS = 24
SIZE = (1280, 720)


@lru_cache(maxsize=16)
def face(path, size):
    f = pg.font.Font(path, size)
    if None in f.metrics("탈출"):
        raise ValueError("Choose a Korean typeface with --font")
    return f


def caption(s, path, line, x, y, size, color=TEXT, center=False):
    f = face(path, size)
    image = f.render(line, True, color)
    rect = image.get_rect(center=(x, y)) if center else image.get_rect(midleft=(x, y))
    if not s.get_rect().contains(rect):
        raise ValueError(f"Caption outside frame: {line}")
    s.blit(image, rect)


def render(s, pair, renderer, path, seconds, results):
    s.fill(BG)
    if seconds < 3:
        text(s, "MAS    /    MULTI-AGENT SIMULATION SANDBOX", 70, 74, 28, MINT)
        caption(s, path, "같은 맵에서 누가 살아남을까?", 70, 205, 64)
        caption(
            s,
            path,
            "에이전트 3명이 전리품을 모아 에너지가 바닥나기 전에 탈출해야 합니다.",
            72,
            298,
            28,
            SUB,
        )
        for i, (number, name) in enumerate(
            [("10", "정책"), ("30", "평가 시드"), ("600", "시뮬레이션")]
        ):
            x = 70 + 386 * i
            pg.draw.rect(s, PANEL, (x, 402, 362, 177), border_radius=14)
            text(s, number, x + 24, 467, 88, MINT)
            caption(s, path, name, x + 27, 539, 24)
        text(s, "PYTHON     /     PYGAME     /     PYTORCH     /     OLLAMA", 72, 652, 24, SUB)
    elif seconds < 24:
        tick = min(140, int((seconds - 3) * 8))
        if 18 <= seconds < 19:
            tick = 120
        elif seconds >= 19:
            tick = min(140, 120 + int((seconds - 19) * 8))
        selected = 1 if tick < 121 else 2
        renderer.draw(s, pair, tick, selected, True, True, "")
        line = next(
            line
            for end, line in (
                (
                    27,
                    "왼쪽은 기본 규칙, 오른쪽은 실패 기록으로 탐색과 귀환 기준을 조정한 팀입니다.",
                ),
                (56, "밝은 영역은 2번의 시야입니다. 색깔별 선은 각 에이전트가 지나온 길입니다."),
                (78, "오른쪽은 53틱과 56틱에 두 명이 탈출해 120점을 확보했습니다."),
                (99, "전리품은 출구에 도착해야 점수로 인정됩니다."),
                (120, "오른쪽은 99틱에 전원 탈출했습니다. 전리품 12개를 모두 확보했습니다."),
                (140, "왼쪽 2번은 출구까지 세 칸을 남기고 에너지가 바닥났습니다."),
                (141, "왼쪽은 두 명이 전리품 7개를 잃었습니다. 최종 점수는 70 대 180입니다."),
            )
            if tick < end
        )
        caption(s, path, line, 640, 686, 25, TEXT, True)
    else:
        text(s, "MAS    /    BENCHMARK      +      600 EPISODES", 68, 63, 27, MINT)
        caption(s, path, "두 맵에서 측정한 평균 팀 점수", 68, 136, 46)
        caption(
            s,
            path,
            "10개 정책 중 5개 표시    ·    최대 180점    ·    점수는 탈출할 때 확정",
            70,
            201,
            23,
            SUB,
        )
        for i, (label, value) in enumerate(results):
            y = 286 + i * 65
            color = MINT if i == 0 else COLORS[0]
            caption(s, path, label, 70, y, 24)
            pg.draw.rect(s, PANEL, (326, y - 12, 740, 24), border_radius=5)
            pg.draw.rect(s, color, (326, y - 12, round(value / 180 * 740), 24), border_radius=5)
            text(s, f"{value:.2f}", 1194, y, 34, color, "midright")
        caption(
            s,
            path,
            "실패 기반 규칙이 평균 1위였지만, 진화 탐색과의 차이는 뚜렷하지 않았습니다.",
            70,
            646,
            25,
            SUB,
        )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("output", type=Path)
    parser.add_argument("--font", default="/System/Library/Fonts/AppleSDGothicNeo.ttc")
    args = parser.parse_args()
    pair = load_pair(Path("docs/demo/actions.jsonl"), 9000, "fm", "failure:22")
    with Path("docs/experiments/09-scores.csv").open() as f:
        rows = list(csv.DictReader(f))
    labels = {
        "failure": "실패 기반 규칙",
        "evolution": "진화 탐색",
        "fm": "기본 규칙 FM",
        "goal": "LLM 목표 선택",
        "ppo": "강화학습 PPO",
    }
    results = [
        (label, mean(int(r["score"]) for r in rows if r["method"] == key))
        for key, label in labels.items()
    ]
    pg.font.init()
    renderer = Renderer()
    surface = pg.Surface(SIZE)
    command = [
        "ffmpeg",
        "-v",
        "error",
        "-n",
        "-f",
        "rawvideo",
        "-pix_fmt",
        "rgb24",
        "-s",
        "1280x720",
        "-r",
        str(FPS),
        "-i",
        "-",
        "-c:v",
        "libx264",
        "-crf",
        "16",
        "-pix_fmt",
        "yuv420p",
        "-movflags",
        "+faststart",
        str(args.output),
    ]
    with subprocess.Popen(command, stdin=subprocess.PIPE) as proc:
        for i in range(30 * FPS):
            render(surface, pair, renderer, args.font, i / FPS, results)
            proc.stdin.write(pg.image.tobytes(surface, "RGB"))
    if proc.returncode:
        raise SystemExit(proc.returncode)


if __name__ == "__main__":
    main()
