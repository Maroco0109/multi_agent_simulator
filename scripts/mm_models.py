"""Read-only inventory of the published RL-11 checkpoints and legacy Q files."""

import hashlib
import json
from io import BytesIO
from pathlib import Path

from final_tiny import CANDIDATES

from mas_sandbox.rl.qlearning import ENCODINGS, QLearner


def inspect(path, kind, expected=None):
    row = dict(kind=kind, path=str(path), status="missing", sha256=None, bytes=0)
    try:
        payload = path.read_bytes()
    except FileNotFoundError:
        return row
    except OSError as exc:
        return dict(row, status="unreadable", detail=str(exc))
    row.update(sha256=hashlib.sha256(payload).hexdigest(), bytes=len(payload))
    if expected is not None and row["sha256"] != expected:
        row["status"] = "hash_mismatch"
        return row
    try:
        if kind in ("q", "legacy_q"):
            raw = json.loads(payload)
            if not isinstance(raw, dict):
                return dict(row, status="invalid")
            row["version"] = raw.get("version")
            if kind == "legacy_q":
                if (
                    type(row["version"]) is not int
                    or row["version"] != 1
                    or type(raw.get("seed")) is not int
                    or type(raw.get("episodes")) is not int
                    or not isinstance(raw.get("table"), dict)
                ):
                    return dict(row, status="invalid")
                return dict(
                    row,
                    status="unsupported",
                    seed=raw["seed"],
                    episodes=raw["episodes"],
                    states=len(raw["table"]),
                    detail="v1 without encoding or scenario",
                )
            model = QLearner.load(path, expected_sha256=expected)
            seed = int(path.stem.rsplit("-", 1)[1])
            arm = path.stem.rsplit("-", 1)[0]
            version = 2 if arm in ("A", "B") else 4
            if model.seed != seed or model.version != version:
                raise ValueError("configuration mismatch")
            row.update(
                seed=model.seed,
                encoding=ENCODINGS[model.version],
                episodes=model.episodes,
                states=len(model.table),
                scenario=model.scenario,
            )
        elif kind == "ppo":
            import ppo
            import torch

            saved = torch.load(BytesIO(payload), map_location="cpu", weights_only=True)
            spec = saved["spec"]
            seed = int(path.stem.split("-")[-1 if path.parent.name == "100k" else 0])
            memory = "none" if path.parent.name == "100k" else path.parent.name
            cfg = ppo.load_scenario_config(Path("configs/resource_race.toml"))
            legacy = "contract" not in spec
            if (
                spec["seed"] != seed
                or spec.get("memory", "none") != memory
                or spec["map"] != cfg.map_sha256
                or spec["shaped"] != (path.parent.name == "100k")
            ):
                raise ValueError("configuration mismatch")
            if not legacy and (
                spec["scenario"] != cfg.to_dict() or spec["contract"] != ppo.ppo_contract()
            ):
                raise ValueError("configuration mismatch")
            net = ppo.model(legacy=legacy, memory=memory)
            net.load_state_dict(saved["weights"])
            optimizer = torch.optim.Adam(net.parameters())
            optimizer.load_state_dict(saved["optimizer"])
            # A temporary generator validates the saved RNG without changing global state.
            torch.Generator().set_state(saved["rng"])
            row.update(
                seed=seed,
                memory=memory,
                spec=spec,
                ticks=saved["ticks"],
                episodes=saved["episodes"],
                parameters=sum(p.numel() for p in net.parameters()),
                resume="legacy_opt_in" if legacy else "supported",
            )
        else:
            raise ValueError("Unknown artifact kind")
        row["status"] = "verified"
    except json.JSONDecodeError as error:
        row.update(status="invalid", detail=str(error))
    except ImportError as error:
        row.update(status="dependency_missing", detail=str(error))
    except (ValueError, KeyError, TypeError, RuntimeError, IndexError) as error:
        status = "config_mismatch"
        row.update(status=status, detail=str(error))
    return row


def inventory():
    rows = []
    docs = Path("docs/experiments")
    q_source = docs / "19-tiny-manifest.json"
    for key, digest in json.loads(q_source.read_text())["checkpoints"].items():
        name, seed = key.rsplit("-", 1)
        row = inspect(Path(f"{CANDIDATES[name]}-{seed}.json"), "q", digest)
        rows.append(dict(row, source=str(q_source), expected_sha256=digest))
    source = docs / "19-race-manifest.json"
    for name, digest in json.loads(source.read_text())["checkpoints"].items():
        row = inspect(Path(name), "ppo", digest)
        rows.append(dict(row, source=str(source), expected_sha256=digest))
    for name in ("qlearning-pilot", "qlearning-43", "qlearning-44"):
        rows.append(inspect(Path(f"runs/{name}.json"), "legacy_q"))
    return rows


if __name__ == "__main__":
    print(json.dumps(inventory(), indent=2))
