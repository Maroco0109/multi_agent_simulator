"""Recover the committed LLM-06.1 D-panel observations by replaying saved actions."""

from llm_carry_pilot import INPUTS
from llm_carry_rollout import SEED, prefix, simulate_carry
from llm_carry_split import load_panel, read
from llm_frozen import world
from llm_pilot import CHECKPOINT
from llm_sft import fingerprints
from llm_splits import BASE, ROOT

from mas_sandbox.core.rng import derive_seed
from mas_sandbox.policies.llm_carry import carry_prompt
from mas_sandbox.policies.llm_goal import Choice
from mas_sandbox.scenarios.cooperation import load_cooperation_config
from mas_sandbox.telemetry.cooperation_log import digest, event

SOURCE = BASE / "llm061-pilot-v1"
SOURCE_DIGEST = "d74902561c802d47c21e569046547af0daceb283731532aac27f8db7019ff303"
ADAPTER = "24156a2f911922a94c80fbab3fe6ccd076539941446dd72214446e86c11d4b7c"


def replay_branch(args, key, branch):
    """Reconstruct every direction observation and verify the trajectory."""
    goals = iter(branch["goals"])
    decisions = iter(branch["decisions"])
    seat = args[-1]

    def next_record(records, prompt):
        record = next(records, None)
        if record is None or record["labels"] != list(prompt.labels):
            raise ValueError("recorded mask differs from replay")
        label = record["label"]
        if type(label) is not int or label not in prompt.labels:
            raise ValueError("invalid replay label")
        return record

    def select(prompt):
        record = next_record(goals, prompt)
        return Choice(record["label"], record["log_probability"])

    def choose(prompt):
        record = next_record(decisions, prompt)
        if record["prompt_hash"] != digest(prompt.text):
            raise ValueError("direction prompt differs from replay")
        # simulate_carry computes the physical metadata itself.
        return {
            k: v
            for k, v in record.items()
            if k
            not in (
                "tick",
                "command",
                "original",
                "moved",
                "blocked",
            )
        }

    frames, agent, actions = simulate_carry(args, select, lambda _: 1, choose)
    if next(goals, None) is not None or next(decisions, None) is not None:
        raise ValueError("unused replay decision")
    for op, record in zip(agent.opportunities, branch["goals"], strict=True):
        if op.fallback or op.tick != record["tick"] or op.event != record["event"]:
            raise ValueError("goal opportunity differs from replay")
    if actions != branch["decisions"]:
        raise ValueError("direction decision differs from physical replay")

    chain = digest((key, seat))
    fork = None
    if actions:
        first_tick = actions[0]["tick"]
    for index, frame in enumerate(frames, 1):
        if actions and index == first_tick:
            fork = prefix(chain, frame)
        chain = event(frame, index, key, chain)["checksum"]
    final = frames[-1]
    actual = dict(
        checksum=chain,
        fork=fork,
        ticks=len(frames),
        sent=final.radio.sent_count,
        energy=sum(a.energy for a in final.state.agents),
        reason=final.state.reason,
        reward=int(final.state.reason == "DELIVERED"),
    )
    if any(branch[k] != v for k, v in actual.items()):
        raise ValueError("replayed trajectory checksum or outcome differs")

    recovered = []
    for record in branch["decisions"]:
        index = record["tick"]
        view = frames[index - 1].views[seat]
        prompt = carry_prompt(view)
        if (
            view.tick != index
            or prompt is None
            or record["labels"] != list(prompt.labels)
            or record["prompt_hash"] != digest(prompt.text)
        ):
            raise ValueError("recovered observation differs from replay")
        recovered.append(
            dict(
                episode_id=key,
                branch=branch["branch"],
                tick=index,
                view=view,
                decision=record,
            )
        )
    return recovered


def observations(tick=lambda: None):
    """Replay all 96 experimental D branches in panel order without model calls."""
    panel = load_panel()
    names = [f"group-{i:02d}.json" for i in range(1, 25)]
    if len(panel) != len(names) or digest(fingerprints(SOURCE, names)) != SOURCE_DIGEST:
        raise ValueError("unexpected carry source fingerprint")
    contract = read(SOURCE / "run.json")["contract"]
    if (
        contract["schema"] != "llm061.v1"
        or contract["seed"] != SEED
        or contract["checkpoint"] != CHECKPOINT
        or contract["adapter"] != ADAPTER
        or contract["inputs"] != fingerprints(ROOT, INPUTS)
    ):
        raise ValueError("unexpected carry source version")
    config = load_cooperation_config(ROOT / "configs/cooperation.toml")
    result = []
    for row, name in zip(panel.values(), names, strict=True):
        group = read(SOURCE / name)
        key = row["episode_id"]
        if (
            any(group[k] != row[k] for k in ("episode_id", "seat", "terrain", "layout_hash"))
            or group["version"] != ADAPTER
            or len(group["branches"]) != 4
        ):
            raise ValueError("carry group identity differs from D panel")
        args = world(config, panel, row)
        for index, branch in enumerate(group["branches"]):
            tick()
            if branch["branch"] != index or branch["seed"] != derive_seed(SEED, key, index):
                raise ValueError("carry branch identity differs")
            result.extend(replay_branch(args, key, branch))
    if (
        len(result) != 183
        or len({r["decision"]["prompt_hash"] for r in result}) != 42
        or digest(fingerprints(SOURCE, names)) != SOURCE_DIGEST
    ):
        raise ValueError("incomplete or changed carry observation set")
    return result
