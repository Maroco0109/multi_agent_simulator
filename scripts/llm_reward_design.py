"""Score completed carry paths offline. No pathfinding information enters a policy."""

from itertools import product

from llm_reward_metrics import PROXIES, summarize
from llm_sequence_stats import branches

from mas_sandbox.core.models import Direction, Position, TileType
from mas_sandbox.scenarios.maps import distances_from

BONUS = 0.1


def distances(grid):
    exits = [
        Position(x, y)
        for y, row in enumerate(grid.tiles)
        for x, tile in enumerate(row)
        if tile is TileType.EXIT
    ]
    if len(exits) != 1:
        raise ValueError("expected a single transport exit")
    target = exits[0]
    return {
        p: (abs(p.x - target.x) + abs(p.y - target.y), d)
        for p, d in distances_from(grid, target).items()
    }


def measure(outcome, start, field):
    """Apply only actual, unblocked cargo moves. Stop the clock at the last intervention."""
    moves = outcome["applied"]
    k = len(moves)
    if k not in (1, 2) or start not in field:
        raise ValueError("missing initial distance or invalid horizon")
    pos = start
    for move in moves:
        if not move["blocked"]:
            pos = pos.moved(Direction[move["command"]])
            if pos not in field:
                raise ValueError("cargo left the reachable grid")
    end = moves[-1]["tick"]
    if end > outcome["ticks"]:
        raise ValueError("move after termination")
    manhattan, bfs = (a - b for a, b in zip(field[start], field[pos], strict=True))
    # LLM-06.6's stored window always extends to t+1, even on the one-step control.
    if k == 2 and manhattan != outcome["window"]["progress"]:
        raise ValueError("inconsistent measured displacement")
    return dict(
        commands="".join(m["command"] for m in moves),
        reward=outcome["reward"],
        terminal=end == outcome["ticks"],
        manhattan=manhattan,
        bfs=bfs,
    )


def observations(tree, grid):
    result = {
        k: dict(
            episode_id=tree["episode_id"], terrain=tree["terrain"], seat=tree["seat"], families=[]
        )
        for k in (1, 2)
    }
    if (tree["origin"] is None) != (tree["choice"] is None):
        raise ValueError("missing or spurious origin")
    if tree["origin"] is None:
        return result
    start = Position(*tree["origin"])
    field = distances(grid)
    for parent in [tree, *branches(tree)]:
        if not branches(parent):
            continue
        k = len(parent["outcome"]["applied"]) + 1
        result[k]["families"].append(
            [measure(child["outcome"], start, field) for child in branches(parent)]
        )
    return result


def mixed_score(reward, progress, horizon):
    if (
        type(reward) is not int
        or reward not in (0, 1)
        or type(progress) is not int
        or horizon not in (1, 2)
        or abs(progress) > horizon
    ):
        raise ValueError("invalid delivery reward or distance change")
    return reward + BONUS * progress / horizon


def check_design(layouts, k, proxy):
    """Bound all scores including terminal outcomes. Keep nonterminal counterexamples."""
    values = {0: [], 1: []}
    margins = []
    examples = []
    for layout in layouts:
        for family in layout["families"]:
            scores = {0: [], 1: []}
            live = {0: [], 1: []}
            for branch in family:
                reward = branch["reward"]
                value = mixed_score(reward, branch[proxy], k)
                scores[reward].append(value)
                values[reward].append(value)
                if not branch["terminal"]:
                    live[reward].append(branch)
            margins.extend(a - b for a, b in product(scores[1], scores[0]))
            if (
                live[0]
                and live[1]
                and max(b[proxy] for b in live[0]) > max(b[proxy] for b in live[1])
            ):
                examples.append(dict(episode_id=layout["episode_id"], branches=live[0] + live[1]))
    if (
        any(v > BONUS for v in values[0])
        or any(v < 1 - BONUS for v in values[1])
        or any(m <= 0 for m in margins)
    ):
        raise ValueError("mixed score violated delivery priority")
    return dict(
        successes=len(values[1]),
        failures=len(values[0]),
        failures_with_bonus=sum(v > 0 for v in values[0]),
        successes_with_penalty=sum(v < 1 for v in values[1]),
        max_failure=max(values[0], default=None),
        min_success=min(values[1], default=None),
        comparable_pairs=len(margins),
        minimum_margin=min(margins, default=None),
        order_preserved=True if margins else None,
        strict_examples=examples,
    )


def decision(summary):
    coverage = summary["eligible_layouts"] >= 12 and all(
        t["eligible_layouts"] >= 2 for t in summary["per_terrain"].values()
    )

    def passes(key):
        metric = summary["metrics"][key]
        return (
            coverage
            and metric["rate"] >= 0.60
            and metric["lower"] > 0.5
            and metric["loo_min"] > 0.5
        )

    return dict(
        sufficient_coverage=coverage,
        manhattan_supported=passes("manhattan"),
        bfs_replacement=passes("bfs") and summary["metrics"]["bfs_minus_manhattan"]["lower"] > 0,
    )


def assess(layouts, horizon):
    summary = summarize(layouts)
    bounded = {key: check_design(layouts, horizon, key) for key in PROXIES}
    for key in PROXIES:
        if (
            len(bounded[key]["strict_examples"])
            != summary["metrics"][key]["strict_counterexample_families"]
        ):
            raise ValueError("counterexample count mismatch")
    return dict(ranking=summary, mixed=bounded)
