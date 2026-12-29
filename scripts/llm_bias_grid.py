"""Counterbalance displayed compass, digit assignment and menu position on one view."""

from dataclasses import replace
from itertools import product

from mas_sandbox.core.models import Position
from mas_sandbox.policies.llm_carry import DIRECTIONS, carry_prompt
from mas_sandbox.policies.llm_prompt import GoalPrompt
from mas_sandbox.telemetry.cooperation_log import digest


def rotated_view(view, turns):
    """Rotate the carry input about the cargo, with positive y pointing down."""
    center = view.cargo
    if center is None or turns not in range(4):
        raise ValueError("invalid rotation or missing cargo")

    def rotate(p):
        x, y = p.x - center.x, p.y - center.y
        for _ in range(turns):
            x, y = -y, x
        return Position(center.x + x, center.y + y)

    return replace(
        view,
        position=rotate(view.position),
        tiles=tuple(replace(t, position=rotate(t.position)) for t in view.tiles),
        peers=tuple(replace(p, position=rotate(p.position)) for p in view.peers),
        supplies=tuple(map(rotate, view.supplies)),
        memory=(),
        inbox=(),
    )


def variants(view):
    original = carry_prompt(view)
    if original is None:
        raise ValueError("no direction choice")
    labels = original.labels
    for r in range(4):
        rotated = carry_prompt(rotated_view(view, r))
        directions = tuple((d + r) % 4 for d in labels)
        if rotated is None or tuple(sorted(directions)) != rotated.labels:
            raise ValueError("rotation changed legal moves")
        prefix, sep, _ = rotated.text.rpartition("\nAllowed ")
        if not sep:
            raise ValueError("unexpected carry prompt")
        for shift, order in product(range(4), range(len(labels))):
            menu = directions[order:] + directions[:order]
            digits = tuple((d + shift) % 4 for d in menu)
            choices = " ".join(
                f"{digit}:{DIRECTIONS[d].name}" for digit, d in zip(digits, menu, strict=True)
            )
            prompt = GoalPrompt(f"{prefix}{sep}{choices}\nDirection:", tuple(sorted(digits)))
            if (r, shift, order) == (0, 0, 0) and prompt != original:
                raise ValueError("identity transform differs")
            yield (r, shift, order), prompt


def build_grid(observations):
    """Deduplicate exact prompts for inference only. Retain each trajectory occurrence."""
    prompts = {}
    grids = {}
    for obs in observations:
        key = obs["decision"]["prompt_hash"]
        if key in grids:
            continue
        grid = {}
        for factors, prompt in variants(obs["view"]):
            name = digest(prompt.text)
            if prompts.setdefault(name, prompt) != prompt:
                raise ValueError("prompt digest collision")
            grid[factors] = name
        if grid[0, 0, 0] != key:
            raise ValueError("source prompt mismatch")
        grids[key] = grid
    return prompts, grids
