"""Local, formation-preserving direction menu for the LLM-06.1 joint controller."""

from mas_sandbox.core.cooperation import PolicyInput
from mas_sandbox.core.models import Direction, Position, TileType
from mas_sandbox.policies.llm_prompt import TILE_CODES, GoalPrompt

DIRECTIONS = tuple(Direction)  # N, E, S, W match the four single-token digits.


def carry_prompt(view: PolicyInput) -> GoalPrompt | None:
    """Use only tiles and occupants visible from both carrier positions."""
    mate = next((p.position for p in view.peers if p.agent_id == view.partner), None)
    if mate is None or view.cargo not in (view.position, mate):
        return None
    origin = view.cargo
    if origin is None or abs(mate.x - view.position.x) + abs(mate.y - view.position.y) != 1:
        return None
    helper = mate if origin == view.position else view.position
    radius = view.vision_radius
    shared = {
        t.position: t.tile
        for t in view.tiles
        if abs(t.position.x - mate.x) + abs(t.position.y - mate.y) <= radius
    }
    occupied = {p.position for p in view.peers if p.agent_id != view.partner}

    def free(p: Position) -> bool:
        return p not in occupied and shared.get(p) in (TileType.EMPTY, TileType.EXIT)

    labels = tuple(
        i for i, d in enumerate(DIRECTIONS) if free(origin.moved(d)) and free(helper.moved(d))
    )
    if len(labels) < 2:
        return None

    def cell(p: Position) -> str:
        if p not in shared:
            return "?"
        if p in occupied:
            return "X"
        return TILE_CODES[shared[p]]

    grid = "/".join(
        "".join(cell(Position(origin.x + x, origin.y + y)) for x in range(-radius, radius + 1))
        for y in range(-radius, radius + 1)
    )
    menu = " ".join(f"{i}:{DIRECTIONS[i].name}" for i in labels)
    return GoalPrompt(
        "Move both carriers one step to deliver cargo to E. Choose one allowed digit.\n"
        "Cargo at center. Right/down positive. N up, E right, S down, W left.\n"
        f"Helper offset {helper.x - origin.x},{helper.y - origin.y}.\n"
        f"Shared view (. floor # wall E exit X occupied ? unknown): {grid}\n"
        f"Allowed {menu}\nDirection:",
        labels,
    )
