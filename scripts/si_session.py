"""SI-02: checkpointable strategy proposals and offline replay, without model calls."""

import argparse
import csv
import json
import os
from collections import Counter
from pathlib import Path
from tempfile import NamedTemporaryFile

from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.core.rng import derive_seed
from mas_sandbox.rl import si_maps
from mas_sandbox.rl.evolution import DEFAULT, DOMAINS, NAMES, config
from mas_sandbox.rl.improvement import options
from mas_sandbox.rl.si_diagnostics import evaluate

FAILURES = ("unseen", "seen_exhausted", "lost_agents", "empty", "collided")
LIMIT = 10
DROP = 10


def contract(seed, arm, model_id, settings):
    train = si_maps.training(seed)
    gate = si_maps.GATE
    if not arm or not model_id:
        raise ValueError("Missing experiment identity")
    maps = si_maps.manifest()
    active = [m for m in maps if m["group"] in (f"train-{seed}", "gate")]
    rules = {s: config(s).to_dict() for s, _ in train + gate}
    return dict(
        schema=1,
        seed=seed,
        arm=arm,
        model_id=model_id,
        settings=settings,
        panel=sha256_hex(canonical_json([active, rules])),
        limit=LIMIT,
        drop=DROP,
        start=list(DEFAULT),
        domains=[list(d) for d in DOMAINS],
    )


def atomic_write(path, text):
    with NamedTemporaryFile(dir=path.parent, delete=False) as f:
        tmp = Path(f.name)
        try:
            f.write(text.encode())
            f.flush()
            os.fsync(f.fileno())
            os.replace(tmp, path)
        finally:
            tmp.unlink(missing_ok=True)


def gate(before, after):
    if not before or before.keys() != after.keys():
        raise ValueError("Unpaired terrains")
    delta = {}
    for terrain, parent in before.items():
        child = after[terrain]
        if parent["games"] <= 0 or child["games"] != parent["games"]:
            raise ValueError("Unpaired episodes")
        delta[terrain] = {k: child[k] - parent[k] for k in ("score", "escaped")}
    if sum(d["escaped"] for d in delta.values()) < 0:
        return "fewer_escapes", delta
    if any(d["score"] < -DROP * before[s]["games"] for s, d in delta.items()):
        return "terrain_drop", delta
    gain = sum(d["score"] for d in delta.values())
    return ("accept" if gain > 0 else "tie" if gain == 0 else "lower_score"), delta


def diagnose(stats):
    counts = {k: sum(row[k] for row in stats.values()) for k in FAILURES}
    primary = max(counts, key=counts.get)
    return dict(
        primary=primary if counts[primary] else None,
        counts=counts,
        agents=sum(r["agents"] for r in stats.values()),
    )


def measure(genes, cases):
    games = []
    stats = evaluate(genes, cases, games=games)
    return stats, [dict(suffix=s, seed=n, **r) for (s, n), r in zip(cases, games, strict=True)]


METHODS = ("recent", "similar", "counterexample")


def adaptive_method(history):
    """Rebuild the selector from this session's completed decisions only."""
    counts = Counter(h["method"] for h in history)
    rewards = Counter()
    for h in history:
        rewards[h["method"]] += h["reward_total"]
    return choose_method(len(history) + 1, counts, rewards)


def choose_method(step, counts, rewards):
    if step == 1:
        return "none"
    if step <= 4:
        return METHODS[step - 2]
    if step % 2:
        return min(METHODS, key=counts.__getitem__)
    # Identical gate sizes make mean total gain and mean per-game gain rank equally.
    return max(METHODS, key=lambda m: rewards[m] / counts[m])


def recall_examples(history, diagnosis, limit, method):
    """Select completed cases from one session, then present them chronologically."""
    if method == "none":
        return []
    if method in ("similar", "counterexample"):

        def rank(h):
            past = h["diagnosis"]
            # All development batches have the same denominator (150 agents).
            if past["agents"] != diagnosis["agents"]:
                raise ValueError("Inconsistent development batch size")
            distance = sum(abs(past["counts"][k] - diagnosis["counts"][k]) for k in FAILURES)
            if (
                method == "counterexample"
                and diagnosis["primary"] is not None
                and past["primary"] == diagnosis["primary"]
                and h["candidate"] is not None
                and h["decision"] not in ("accept", "error")
            ):
                return -1, -h["step"]
            return distance, -h["step"]

        selected = sorted(sorted(history, key=rank)[:limit], key=lambda h: h["step"])
    elif method == "recent":
        selected = history[max(0, len(history) - limit) :]
    else:
        raise ValueError("Unknown retrieval method")
    return [
        dict(
            step=h["step"],
            decision=h["decision"],
            diagnosis=h["diagnosis"],
            response=h["response"] if h["candidate"] is not None else None,
        )
        for h in selected
    ]


class ProposalLoop:
    """Shared SI proposal, selection and gate rules, independent of storage."""

    @property
    def active(self):
        return tuple(self.history[-1]["active"]) if self.history else DEFAULT

    def state(self):
        step = len(self.history) + 1
        seen = {DEFAULT}
        seen.update(tuple(h["candidate"]) for h in self.history if h["candidate"] is not None)
        return dict(
            step=step,
            active=self.active,
            version=sum(h["decision"] == "accept" for h in self.history),
            seen=sorted(seen),
            rng_seed=derive_seed(self.identity["seed"], "si", step),
        )

    def can_prepare(self):
        return (
            len(self.history) < LIMIT
            and not (
                len(self.history) >= 3 and all(h["decision"] == "error" for h in self.history[-3:])
            )
            and bool(options(self.active, set(self.state()["seen"])))
        )

    def retrieve(self, step, diagnosis, limit, retrieval):
        method = adaptive_method(self.history) if retrieval == "adaptive" else retrieval
        return method, recall_examples(self.history, diagnosis, limit, method)

    def make_request(self):
        state = self.state()
        menu = options(self.active, set(state["seen"]))
        recall = self.identity["settings"].get("recall", 0)
        if type(recall) is not int or not 0 <= recall <= 3:
            raise ValueError("At most three completed experiences")
        stats, games = self.measure(self.active, si_maps.training(self.identity["seed"]))
        diagnosis = diagnose(stats)
        retrieval = self.identity["settings"].get("retrieval", "recent")
        method, examples = self.retrieve(state["step"], diagnosis, recall, retrieval)
        request = dict(
            parameters=dict(zip(NAMES, self.active, strict=True)),
            summary=stats,
            diagnosis=diagnosis,
            examples=examples,
            menu=menu,
        )
        if "instruction" in self.identity["settings"]:
            request["instruction"] = self.identity["settings"]["instruction"]
        prompt = canonical_json(request)
        event = dict(
            step=state["step"],
            parent=self.active,
            version_before=state["version"],
            diagnosis=diagnosis,
            summary=stats,
            recall=[h["step"] for h in examples],
            **({"method": method} if retrieval == "adaptive" else {}),
            prompt=prompt,
            games={"train": games},
        )
        return event, menu, state["rng_seed"]

    @staticmethod
    def answer(event, menu, response):
        usage = {}
        if isinstance(response, tuple):
            response, usage = response
        valid = (
            isinstance(response, dict)
            and set(response) == {"choice"}
            and isinstance(response["choice"], str)
        )
        candidate = menu.get(response["choice"]) if valid else None
        return dict(
            event, response=response, candidate=candidate, **({"usage": usage} if usage else {})
        )

    def decide(self):
        if self.pending is None:
            raise ValueError("No saved proposal")
        event = dict(self.pending, games=dict(self.pending["games"]))
        before, after, delta = {}, {}, {}
        candidate = event["candidate"]
        decision = "error"
        if candidate is not None:
            before, event["games"]["parent"] = self.measure(self.active, si_maps.GATE)
            after, event["games"]["candidate"] = self.measure(tuple(candidate), si_maps.GATE)
            decision, delta = gate(before, after)
        active = candidate if decision == "accept" else self.active
        if "method" in event:
            event["reward_total"] = (
                sum(d["score"] for d in delta.values())
                if decision == "accept" and event["method"] != "none"
                else 0
            )
        return dict(
            event,
            before=before,
            after=after,
            delta=delta,
            decision=decision,
            active=active,
            version=event["version_before"] + int(decision == "accept"),
        )


class Session(ProposalLoop):
    """One isolated arm/seed. Only checkpoint.json is authoritative; exports are rebuilt."""

    def __init__(self, out, identity, *, resume=False, evaluator=None):
        self.measure = evaluator or measure
        self.out = out
        self.identity = identity
        self.path = out / "checkpoint.json"
        self._response_unsaved = False
        self.history = []
        self.pending = None
        if resume:
            saved = json.loads(self.path.read_text())
            data = saved["data"]
            if saved["digest"] != sha256_hex(canonical_json(data)) or canonical_json(
                data["identity"]
            ) != canonical_json(identity):
                raise ValueError("Checkpoint integrity or experiment mismatch")
            self.history = data["history"]
            self.pending = data["pending"]
            if canonical_json(self.state()) != canonical_json(data["state"]):
                raise ValueError("Recovery state mismatch")
        else:
            out.mkdir(parents=True, exist_ok=False)
            self.save()

    def save(self):
        data = dict(
            identity=self.identity, history=self.history, pending=self.pending, state=self.state()
        )
        atomic_write(
            self.path,
            canonical_json(dict(data=data, digest=sha256_hex(canonical_json(data)))) + "\n",
        )

    def prepare(self, respond):
        if self.pending is None:
            if not self.can_prepare():
                return False
            event, menu, rng = self.make_request()
            response = respond(event["step"], event["prompt"], tuple(menu), rng)
            self.pending = self.answer(event, menu, response)
            self._response_unsaved = True
        self._persist_response()
        return True

    def _persist_response(self):
        # Retry the same response on write failure without calling the proposer again.
        if self._response_unsaved:
            self.save()
            self._response_unsaved = False

    def finish(self):
        self._persist_response()
        pending = self.pending
        self.history.append(self.decide())
        self.pending = None
        try:
            self.save()
        except BaseException:
            self.history.pop()
            self.pending = pending
            raise

    def export(self):
        export_history(self.out, self.history)


def export_history(out, history):
    events = []
    games = []
    with (out / "summary.csv").open("w") as f:
        writer = csv.writer(f, lineterminator="\n")
        writer.writerow(["step", "version", "primary", "decision", "score_delta", "escape_delta"])
        for h in history:
            events.append(canonical_json({k: v for k, v in h.items() if k != "games"}))
            for role in ("train", "parent", "candidate"):
                for row in h["games"].get(role, []):
                    games.append(canonical_json(dict(step=h["step"], role=role, **row)))
            writer.writerow(
                [
                    h["step"],
                    h["version"],
                    h["diagnosis"]["primary"],
                    h["decision"],
                    *(
                        sum(d[k] for d in h["delta"].values()) if h["delta"] else ""
                        for k in ("score", "escaped")
                    ),
                ]
            )
    for name, rows in (("history", events), ("games", games)):
        atomic_write(out / f"{name}.jsonl", "".join(r + "\n" for r in rows))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("out", type=Path)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--pause-after-response", type=int, choices=range(1, 6))
    args = parser.parse_args()
    with Path("docs/experiments/08-history.csv").open() as f:
        tape = [
            r["choice"] for r in csv.DictReader(f) if r["seed"] == "11" and r["method"] == "random"
        ]
    if len(tape) != 5:
        raise ValueError("Incomplete ADV-07 proposal tape")
    identity = contract(
        11, "replay", "adv07-random-11", dict(tape=sha256_hex(canonical_json(tape)), recall=3)
    )
    session = Session(args.out, identity, resume=args.resume)
    while len(session.history) < len(tape):
        if not session.prepare(lambda i, *_: {"choice": tape[i - 1]}):
            break
        if args.pause_after_response == session.pending["step"]:
            break
        session.finish()
    session.export()
    print(session.state(), Counter(h["decision"] for h in session.history))


if __name__ == "__main__":
    main()
