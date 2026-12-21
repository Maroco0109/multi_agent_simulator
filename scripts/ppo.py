"""Shared-policy PPO. Run with PYTHONPATH=src and the isolated Torch interpreter."""

import argparse
import json
import statistics
import time
import warnings
from pathlib import Path

import torch
from torch import nn
from torch.distributions import Categorical

from mas_sandbox.core.models import AgentStatus, ResourceType, TileType
from mas_sandbox.rl.environment import ACTIONS, RaceEnv, action_mask, ppo_contract
from mas_sandbox.rl.ppo_memory import WIDTH, Memory
from mas_sandbox.scenarios.config import load_scenario_config


def encode(obs, *, legacy=False):
    """7×7 local channels: known, walls, exits, loot, supply, other agents."""
    x, y = obs.self_position()
    features = [0.0] * (49 * 6)

    def mark(pos, channel):
        dx, dy = pos.x - x, pos.y - y
        if abs(dx) <= 3 and abs(dy) <= 3:
            features[49 * channel + 7 * (dy + 3) + dx + 3] = 1.0

    for tile in obs.visible_tiles:
        mark(tile.position, 0)
        if tile.tile is TileType.WALL:
            mark(tile.position, 1)
        elif tile.tile is TileType.EXIT:
            mark(tile.position, 2)
    for resource in obs.visible_resources:
        mark(resource.position, 3 if resource.type is ResourceType.LOOT else 4)
    for other in obs.visible_agents:
        mark(other.position, 5)
    features.extend([obs.self_energy() / obs.max_energy(), obs.self_state.inventory / 12])
    if not legacy:
        features.append((obs.public_rules.max_ticks - obs.tick + 1) / obs.public_rules.max_ticks)
    return features


def model(*, legacy=False, memory="none"):
    if legacy and memory != "none":
        raise ValueError("Legacy PPO cannot use memory")
    net = nn.Sequential(
        nn.Linear(296 if legacy else 297, 64), nn.Tanh(), nn.Linear(64, len(ACTIONS) + 1)
    )

    if WIDTH[memory]:
        # Keep baseline parameters and the subsequent RNG stream identical at initialization.
        with torch.random.fork_rng(devices=[]), torch.no_grad():
            layer = nn.Linear(297 + WIDTH[memory], 64)
            layer.weight.zero_()
            layer.weight[:, :297].copy_(net[0].weight)
            layer.bias.copy_(net[0].bias)
            net[0] = layer
    net.memory_mode = memory
    return net


def distribution(net, x, mask):
    out = net(x)
    return Categorical(logits=out[:, :-1].masked_fill(~mask, -1e9)), out[:, -1]


def advantages(rewards, values, bootstrap):
    """One trajectory. Only legacy truncation uses a nonzero bootstrap."""
    result = []
    gae = 0.0
    for reward, value in zip(reversed(rewards), reversed(values), strict=True):
        gae = reward + 0.99 * bootstrap - value + 0.99 * 0.95 * gae
        result.append(gae)
        bootstrap = value
    return result[::-1]


@torch.no_grad()
def episode(net, env, seed, batch=None, *, timings=None):
    views = env.reset(seed)
    paths = {key: [] for key in views}
    mode = getattr(net, "memory_mode", "none")
    memories = {key: Memory(mode) for key in views} if mode != "none" else {}
    total = 0
    while views:
        if timings is not None:
            start = time.perf_counter_ns()
        ids = list(views)
        features = [encode(v, legacy=env.legacy_timeout) for v in views.values()]
        if memories:
            for key, row in zip(ids, features, strict=True):
                row.extend(memories[key].features(views[key]))
        x = torch.tensor(features)
        mask = torch.tensor([action_mask(v) for v in views.values()])
        dist, values = distribution(net, x, mask)
        chosen = dist.sample()
        if timings is not None:
            timings.append(time.perf_counter_ns() - start)
        logp = dist.log_prob(chosen)
        views, rewards, done, timeout, scores = env.step(
            {key: ACTIONS[idx] for key, idx in zip(ids, chosen.tolist(), strict=True)}
        )
        total += sum(scores.values())
        if batch is None:
            continue
        for i, key in enumerate(ids):
            path = paths[key]
            path.append((x[i], mask[i], chosen[i], logp[i], values[i].item(), rewards[key] / 20))
            if done[key] or timeout[key]:
                last = 0.0
                if timeout[key]:
                    last = net(torch.tensor(encode(env.final_observations[key], legacy=True)))[
                        -1
                    ].item()
                adv = advantages([v[5] for v in path], [v[4] for v in path], last)
                for row, g in zip(path, adv, strict=True):
                    batch.append((*row[:4], g, g + row[4]))
    winners = [a for a in env.state.agents if a.status is AgentStatus.EXTRACTED]
    return total, len(winners) / len(paths), sum(a.inventory for a in winners), env.state.tick


def update(net, optimizer, batch, device):
    x, mask, a, old, adv, targets = zip(*batch, strict=True)
    x, mask, a, old = [torch.stack(v).to(device) for v in (x, mask, a, old)]
    adv = torch.tensor(adv, device=device)
    targets = torch.tensor(targets, device=device)
    adv = (adv - adv.mean()) / (adv.std(unbiased=False) + 1e-8)
    for _ in range(4):
        for idx in torch.randperm(len(batch)).split(256):
            idx = idx.to(device)
            dist, v = distribution(net, x[idx], mask[idx])
            ratio = (dist.log_prob(a[idx]) - old[idx]).exp()
            surrogate = torch.minimum(ratio * adv[idx], ratio.clamp(0.8, 1.2) * adv[idx])
            loss = (
                -surrogate.mean()
                + 0.5 * (v - targets[idx]).square().mean()
                - 0.01 * dist.entropy().mean()
            )
            optimizer.zero_grad()
            loss.backward()
            nn.utils.clip_grad_norm_(net.parameters(), 0.5, error_if_nonfinite=True)
            optimizer.step()


def evaluate(actor, *, legacy=False):
    env = RaceEnv(
        load_scenario_config(Path("configs/resource_race_rooms.toml")), legacy_timeout=legacy
    )
    with torch.random.fork_rng(devices=[]):
        rows = []
        for seed in range(3000, 3030):
            torch.manual_seed(seed)
            rows.append(episode(actor, env, seed))
    return dict(
        zip(
            ("score", "extraction", "secured", "ticks"),
            map(statistics.fmean, zip(*rows, strict=True)),
            strict=True,
        )
    )


def train(args):
    torch.set_num_threads(1)
    torch.manual_seed(args.seed)
    settings = load_scenario_config(Path("configs/resource_race.toml"))
    spec = dict(seed=args.seed, shaped=args.shaped, device=args.device, map=settings.map_sha256)
    memory = getattr(args, "memory", "none")
    if memory != "none":
        spec["memory"] = memory
    saved = None
    if args.resume:
        saved = torch.load(args.out, map_location="cpu", weights_only=True)
    elif args.out.exists():
        raise FileExistsError("choose another output or --resume")
    legacy = saved is not None and "contract" not in saved["spec"]
    if not legacy:
        spec.update(scenario=settings.to_dict(), contract=ppo_contract())
    elif not getattr(args, "allow_legacy_resume", False):
        raise ValueError("legacy checkpoint requires --allow-legacy-resume")
    if saved is not None and saved["spec"] != spec:
        raise ValueError("checkpoint configuration mismatch")
    if legacy:
        warnings.warn(
            "Resuming legacy checkpoint with unverified rules and timeout bootstrap", stacklevel=2
        )
    env = RaceEnv(settings, shaped=args.shaped, legacy_timeout=legacy)
    actor = model(legacy=legacy, memory=memory)
    learner = model(legacy=legacy, memory=memory).to(args.device)
    learner.load_state_dict(actor.state_dict())
    optimizer = torch.optim.Adam(learner.parameters(), lr=0.0005)
    ticks = count = 0
    history = []
    if saved is not None:
        learner.load_state_dict(saved["weights"])
        actor.load_state_dict(saved["weights"])
        optimizer.load_state_dict(saved["optimizer"])
        torch.set_rng_state(saved["rng"])
        ticks, count, history = saved["ticks"], saved["episodes"], saved["history"]
    before = evaluate(actor, legacy=legacy) if not args.skip_eval else None
    start = time.perf_counter()
    initial = ticks
    while ticks < args.steps:
        batch = []
        scores = []
        for _ in range(4):
            score, _, _, length = episode(actor, env, 100000 + count, batch)
            ticks += length
            count += 1
            scores.append(score)
        update(learner, optimizer, batch, args.device)
        actor.load_state_dict(learner.state_dict())
        history.append((ticks, statistics.fmean(scores)))
        temp = args.out.with_suffix(".partial")
        torch.save(
            dict(
                spec=spec,
                weights=actor.state_dict(),
                optimizer=optimizer.state_dict(),
                rng=torch.get_rng_state(),
                ticks=ticks,
                episodes=count,
                history=history,
            ),
            temp,
        )
        temp.replace(args.out)
    elapsed = time.perf_counter() - start
    after = evaluate(actor, legacy=legacy) if not args.skip_eval else None
    result = dict(
        spec=spec,
        ticks=ticks,
        episodes=count,
        seconds=elapsed,
        steps_per_second=(ticks - initial) / elapsed if elapsed else 0.0,
        before=before,
        after=after,
        history=history,
    )
    args.out.with_suffix(".json").write_text(json.dumps(result, indent=2))
    print(args.out, ticks, elapsed, before, after, flush=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--steps", type=int, default=1000)
    parser.add_argument("--seed", type=int, default=11)
    parser.add_argument("--device", choices=("cpu", "mps"), default="cpu")
    parser.add_argument("--memory", choices=tuple(WIDTH), default="none")
    parser.add_argument("--shaped", action="store_true")
    parser.add_argument("--resume", action="store_true")
    parser.add_argument(
        "--allow-legacy-resume",
        action="store_true",
        help="Accept missing scenario metadata on an old checkpoint",
    )
    parser.add_argument("--skip-eval", action="store_true")
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    if args.steps < 1 or args.out.suffix != ".pt":
        parser.error("positive steps and .pt output required")
    train(args)
