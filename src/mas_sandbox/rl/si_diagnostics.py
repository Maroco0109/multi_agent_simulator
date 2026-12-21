"""Per-terrain failure counts using only action-time observations for exit discovery."""

from mas_sandbox.core.actions import Outcome
from mas_sandbox.core.models import AgentStatus, TileType
from mas_sandbox.rl.evolution import NAMES, POLICY, Genome, config
from mas_sandbox.rl.si_maps import Cases
from mas_sandbox.runner.episode import EpisodeRunner

COUNTERS = (
    "games agents score escaped unseen seen_not_arrived arrived_not_escaped "
    "exhausted timeout collisions lost empty seen_exhausted lost_agents collided"
).split()


def evaluate(
    genes: Genome, cases: Cases, *, games: list[dict[str, int]] | None = None
) -> dict[str, dict[str, int]]:
    """Counts use agents as denominator except games, score, collisions and lost loot."""
    params = {POLICY: dict(zip(NAMES, genes, strict=True))}
    groups: dict[str, dict[str, int]] = {}
    for suffix, seed in cases:
        row = dict.fromkeys(COUNTERS, 0)
        runner = EpisodeRunner(config(suffix), seed, [POLICY] * 3, policy_params=params)
        seen: set[str] = set()
        arrived: set[str] = set()
        collided: set[str] = set()
        while not runner.done:
            frame = runner.step()
            if any(d.fallback for d in frame.decisions):
                raise RuntimeError(f"Policy fallback: {genes}, {seed}")
            for key, obs in frame.observations.items():
                if any(tile.tile is TileType.EXIT for tile in obs.visible_tiles):
                    seen.add(key)
                if obs.tile_at(obs.self_position()) is TileType.EXIT:
                    arrived.add(key)
            for record in frame.result.records:
                if record.outcome is Outcome.COLLISION_LOST:
                    row["collisions"] += 1
                    collided.add(record.agent_id)
        assert runner.result is not None
        agents = runner.result.agents
        escaped = {a.agent_id for a in agents if a.status is AgentStatus.EXTRACTED}
        exhausted = {a.agent_id for a in agents if a.status is AgentStatus.EXHAUSTED}
        row["games"] += 1
        row["agents"] += len(agents)
        row["score"] += sum(a.score for a in agents)
        row["escaped"] += len(escaped)
        row["unseen"] += len(agents) - len(seen)
        row["seen_not_arrived"] += len(seen - arrived)
        row["arrived_not_escaped"] += len(arrived - escaped)
        row["exhausted"] += len(exhausted)
        row["timeout"] += sum(a.status is AgentStatus.TIMED_OUT for a in agents)
        row["lost"] += sum(a.inventory for a in agents if a.agent_id not in escaped)
        row["lost_agents"] += sum(a.inventory > 0 and a.agent_id not in escaped for a in agents)
        row["empty"] += sum(a.inventory == 0 and a.agent_id in escaped for a in agents)
        row["seen_exhausted"] += len(seen & exhausted)
        row["collided"] += len(collided)
        if games is not None:
            games.append(row)
        group = groups.setdefault(suffix, dict.fromkeys(COUNTERS, 0))
        for key, value in row.items():
            group[key] += value
    return groups
