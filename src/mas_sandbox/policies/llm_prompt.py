"""Serialize local cooperation observations for the four-label goal policy."""

from collections.abc import Callable, Mapping
from dataclasses import dataclass
from types import MappingProxyType

from mas_sandbox.core.cooperation import PolicyInput
from mas_sandbox.core.models import Position, TileType

GOALS = MappingProxyType({0: "EXPLORE", 1: "GATHER", 2: "SUPPORT", 3: "SUPPLY"})
TILE_CODES = MappingProxyType({TileType.EMPTY: ".", TileType.WALL: "#", TileType.EXIT: "E"})
TOKEN_LIMIT = 512


class PromptTooLong(ValueError):
    """Essential local observation exceeds the budget."""


@dataclass(frozen=True)
class GoalPrompt:
    text: str
    labels: tuple[int, ...]


def build_prompt(
    view: PolicyInput,
    menu: Mapping[int, Position | None],
    event: str,
    count_tokens: Callable[[str], int] | None = None,
) -> GoalPrompt:
    """Count the complete prompt including fixed instructions before retaining memory.

    Without a tokenizer, ASCII byte length is a conservative provisional budget.
    The actual templated token budget must be checked by the model adapter.
    """
    if not menu or any(label not in GOALS for label in menu):
        raise ValueError("invalid goal menu")
    labels = tuple(sorted(menu))
    counter = count_tokens or (lambda text: len(text.encode("utf-8")))

    def relative(p: Position | None) -> str:
        if p is None:
            return "-"
        return f"{p.x - view.position.x},{p.y - view.position.y}"

    observed = {tile.position: TILE_CODES[tile.tile] for tile in view.tiles}
    radius = view.vision_radius
    rows = [
        "".join(
            observed.get(Position(view.position.x + x, view.position.y + y), "?")
            for x in range(-radius, radius + 1)
        )
        for y in range(-radius, radius + 1)
    ]
    lifetimes: dict[str, list[int]] = {}
    for msg in view.inbox:
        target = relative(msg.target) if isinstance(msg.target, Position) else msg.target
        key = f"{msg.sender} {msg.kind} {msg.subject} {target}"
        lifetimes.setdefault(key, []).append(msg.expires_tick - view.tick)
    messages = [
        f"{key} ttl={','.join(map(str, sorted(values)))}"
        for key, values in sorted(lifetimes.items())
    ]
    core = [
        "Choose an allowed goal digit. Deliver cargo with two agents.",
        "Relative x,y; right/down positive.",
        f"Self {view.agent_id} energy {view.energy}; radio {view.messages_left}; event {event}.",
        "View (. floor # wall E exit ? unknown): " + "/".join(rows),
        "Peers "
        + (
            " ".join(
                f"{peer.agent_id}@{relative(peer.position)}"
                for peer in sorted(view.peers, key=lambda peer: peer.agent_id)
            )
            or "-"
        ),
        "Supplies " + (" ".join(sorted(relative(p) for p in view.supplies)) or "-"),
        f"Cargo {relative(view.cargo)}; partner {view.partner or '-'}.",
        "Inbox " + ("; ".join(messages) or "-"),
        "Allowed "
        + " ".join(f"{label}:{GOALS[label]}@{relative(menu[label])}" for label in labels),
    ]
    memory = sorted(
        (tile for tile in view.memory if tile.position not in observed),
        key=lambda tile: (
            abs(tile.position.x - view.position.x) + abs(tile.position.y - view.position.y),
            tile.position.y - view.position.y,
            tile.position.x - view.position.x,
        ),
    )
    retained: list[str] = []

    def render(memory_items: list[str]) -> str:
        return "\n".join((*core, "Memory " + (" ".join(memory_items) or "-"), "Goal:"))

    text = render(retained)
    if counter(text) > TOKEN_LIMIT:
        raise PromptTooLong("prompt too long")
    for tile in memory:
        item = f"{relative(tile.position)}:{TILE_CODES[tile.tile]}"
        candidate = render([*retained, item])
        if counter(candidate) > TOKEN_LIMIT:
            break
        retained.append(item)
        text = candidate
    return GoalPrompt(text, labels)
