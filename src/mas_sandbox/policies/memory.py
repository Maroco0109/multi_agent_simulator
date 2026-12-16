"""Only observed tiles and resources persist between decisions."""

from dataclasses import dataclass, field

from mas_sandbox.core.models import Position, ResourceType, TileType
from mas_sandbox.core.observation import Observation


@dataclass
class WorldMemory:
    tiles: dict[Position, TileType] = field(default_factory=dict)
    resources: dict[Position, ResourceType] = field(default_factory=dict)
    last_seen: dict[Position, int] = field(default_factory=dict)

    def update(self, observation: Observation) -> None:
        for tile in observation.visible_tiles:
            self.tiles[tile.position] = tile.tile
            self.last_seen[tile.position] = observation.tick
            self.resources.pop(tile.position, None)
        for resource in observation.visible_resources:
            self.resources[resource.position] = resource.type
