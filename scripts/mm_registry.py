"""MM-02: register verified local experiments and switch active versions."""

import argparse
import json
import shutil
from collections import Counter
from pathlib import Path

from mas_sandbox import registry as reg
from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.rl.evolution import DEFAULT, NAMES, POLICY


def checkpoints():
    from mm_models import inventory

    rows = inventory()
    counts = Counter((r["kind"], r["status"]) for r in rows)
    if counts != {("q", "verified"): 40, ("ppo", "verified"): 15, ("legacy_q", "unsupported"): 3}:
        raise ValueError(f"Unexpected MM-01 results: {counts}")
    for row in rows:
        path = Path(row["path"])
        kind = row["kind"]
        name = path.stem
        if kind == "ppo" and path.parent.name != "100k":
            name = f"{row['memory']}-{row['seed']}"
        capability = "resume"
        if kind == "legacy_q":
            capability = "unsupported"
        elif row.get("resume") == "legacy_opt_in":
            capability = "inference"
        evaluation = {"q": "RL-11 tiny", "ppo": "RL-11 race", "legacy_q": None}[kind]
        metadata = dict(row, code_revision=None, evaluation_set=evaluation)
        yield (f"{kind}:{name}", 1, kind, capability, metadata, path.read_bytes(), row["sha256"])


def strategy(name, version, genes, metadata, *, prefix="si"):
    params = dict(zip(NAMES, genes, strict=True))
    payload = canonical_json({POLICY: params}).encode()
    return (
        f"{prefix}:{name}",
        version,
        "strategy",
        "inference",
        metadata,
        payload,
        reg.sha(payload),
        version - 1 if version else None,
    )


FROZEN = Path("docs/experiments/25-frozen.json")


def verified_sessions():
    from si_final import SOURCES, equal, freeze

    frozen, _ = freeze(Path("runs"))
    equal(frozen, json.loads(FROZEN.read_text()))
    sessions = []
    for row in frozen["strategies"][1:]:
        arm, seed = row["arm"], row["train_seed"]
        stage = next(stage for stage, arms in SOURCES if arm in arms)
        name = f"{arm}-{seed}"
        path = Path(f"runs/si-{stage}/{name}/checkpoint.json")
        data = json.loads(path.read_text())["data"]
        equal(reg.sha(canonical_json(data).encode()), row["checkpoint"])
        sessions.append((path, data, row))
    return frozen, sessions


def strategies():
    from si_final import equal

    frozen, sessions = verified_sessions()
    common = dict(source=str(FROZEN), panel=frozen["panel"], code_revision=None, status="verified")
    yield strategy("FM", 0, DEFAULT, dict(common, seed=None, evaluation_set="SI final"))
    for path, data, row in sessions:
        name, seed = path.parent.name, row["train_seed"]
        identity = data["identity"]
        meta = dict(
            common,
            seed=seed,
            path=str(path),
            identity=identity,
            checkpoint=row["checkpoint"],
            evaluation_set="SI gate",
        )
        genes = identity["start"]
        yield strategy(name, 0, genes, dict(meta, step=0))
        for event in data["history"]:
            if event["decision"] == "accept":
                genes = event["active"]
                score = sum(v["score"] for v in event["after"].values())
                yield strategy(
                    name, event["version"], genes, dict(meta, step=event["step"], score=score)
                )
        equal(genes, row["genes"])


def ingest(db, root):
    from si_pilot import guard, resources

    initial = resources()
    guard(initial, initial)
    records = [*checkpoints(), *strategies()]
    size = sum(len(r[5]) for r in records) + 16 * 2**20
    used = sum(p.stat().st_size for p in root.rglob("*") if p.is_file())
    if used + size > 2**31 or shutil.disk_usage(root).free - size < 20 * 2**30:
        raise RuntimeError("Disk budget exceeded")
    guard(resources(), initial)
    before = db.total_changes
    with db:
        db.execute("BEGIN IMMEDIATE")
        for record in records:
            reg.register(db, root, *record)
    return dict(
        changes=db.total_changes - before,
        versions=len(records),
        artifacts=db.execute("SELECT count(*) FROM artifacts").fetchone()[0],
        audit=reg.audit(db, root),
    )


def report(db, root, args):
    if args.command == "register":
        return ingest(db, root)
    if args.command == "audit":
        return reg.audit(db, root)
    if args.command == "verify-resume":
        from mm_resume import verify_resume

        return verify_resume(
            reg.resolve(db, root, "q:D-11", 1), reg.resolve(db, root, "ppo:none-11", 1)
        )
    if args.command == "list":
        return [
            dict(row, active=reg.active(db, row["model"]))
            for row in db.execute(
                "SELECT model,kind,capability,max(version) AS latest "
                "FROM versions GROUP BY model ORDER BY model"
            )
        ]
    if args.command == "activate":
        reg.activate(db, root, args.model, args.version, args.reason)
    if args.command in ("show", "verify-strategy"):
        version = args.version if args.version is not None else reg.active(db, args.model)
        row = db.execute(
            "SELECT v.*,a.bytes FROM versions v JOIN artifacts a USING(digest) "
            "WHERE model=? AND version=?",
            (args.model, version),
        ).fetchone()
        if row is None:
            raise ValueError("No such version or no active version. Specify a registered version.")
        if args.command == "verify-strategy":
            from si_session import measure

            from mas_sandbox.rl import si_maps

            path = reg.resolve(db, root, args.model, version)
            metadata = json.loads(row["metadata"])
            if row["kind"] != "strategy" or "score" not in metadata:
                raise ValueError("Select an accepted strategy with a recorded gate score")
            params = json.loads(path.read_bytes())[POLICY]
            genes = tuple(params[name] for name in NAMES)
            stats, _ = measure(genes, si_maps.GATE)
            score = sum(group["score"] for group in stats.values())
            if score != metadata["score"]:
                raise ValueError("Gate score mismatch")
            return dict(
                model=args.model, version=version, genes=genes, score=score, digest=path.name
            )
        return dict(
            row,
            metadata=json.loads(row["metadata"]),
            artifact=f"artifacts/{row['digest']}",
            active=reg.active(db, args.model),
        )
    return [
        dict(r)
        for r in db.execute("SELECT * FROM activations WHERE model=? ORDER BY id", (args.model,))
    ]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    commands = parser.add_subparsers(dest="command", required=True)
    for name in ("register", "audit", "list", "verify-resume"):
        commands.add_parser(name)
    for name in ("show", "activate", "history", "verify-strategy"):
        command = commands.add_parser(name)
        command.add_argument("model")
        if name == "activate":
            command.add_argument("version", type=int)
            command.add_argument("--reason", required=True)
        elif name in ("show", "verify-strategy"):
            command.add_argument("version", nargs="?", type=int)
    args = parser.parse_args()
    with reg.connect(args.root, create=args.command == "register") as db:
        print(json.dumps(report(db, args.root, args), indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
