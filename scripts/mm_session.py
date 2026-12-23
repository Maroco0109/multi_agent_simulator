"""MM-04: checkpoint each proposal in SQLite, with explicit, optional exports."""

import argparse
import json
from pathlib import Path

from mm_history import SessionHistory
from mm_history import events as iter_events
from mm_migrate import backup_registry, insert_rows, project, upgrade
from mm_recall import retrieve
from mm_registry import strategy
from si_session import ProposalLoop, contract, export_history, measure

from mas_sandbox import registry
from mas_sandbox.core.canonical import canonical_json, sha256_hex
from mas_sandbox.core.rng import derive_seed


def setup(db, root):
    upgrade(db, root)
    if db.execute("PRAGMA user_version").fetchone()[0] == 2:
        backup_registry(db, root, "mm04")
        db.executescript("""
            BEGIN IMMEDIATE;
            CREATE TABLE requests (
                session_id TEXT NOT NULL REFERENCES sessions,
                step INTEGER NOT NULL CHECK(step>0),
                request_id TEXT NOT NULL UNIQUE,
                phase TEXT NOT NULL CHECK(phase IN ('request','response','done')),
                payload TEXT,
                digest TEXT NOT NULL,
                PRIMARY KEY(session_id,step),
                CHECK((phase='done') = (payload IS NULL))
            ) STRICT;
            PRAGMA user_version=3;
            COMMIT;
        """)


def history_rows(db, sid, *, games=False):
    result = []
    for event in iter_events(db, sid):
        key = (sid, event["step"])
        if games:
            event["games"] = {}
            for role, payload in db.execute(
                "SELECT role,payload FROM games WHERE session_id=? AND step=? "
                "ORDER BY role,position",
                key,
            ):
                event["games"].setdefault(role, []).append(json.loads(payload))
        result.append(event)
    return result


class SQLiteSession(ProposalLoop):
    """Single writer. Completed steps and at most one unfinished proposal per session."""

    def __init__(self, root, run_id, identity, *, resume=False, evaluator=None):
        self.root, self.run_id, self.identity = root, run_id, identity
        self.sid = f"{run_id}/{identity['arm']}-{identity['seed']}"
        self.model = f"live:{self.sid}"
        self.measure = evaluator or measure
        self.history = SessionHistory(root, self.sid, identity)
        self.pending = None
        self.unanswered = None
        self._unsaved_response = None
        with registry.connect(root, create=not resume) as db:
            if resume:
                self.restore(db)
                return
            setup(db, root)
            with db:
                db.execute("BEGIN IMMEDIATE")
                self.register(db, 0, self.active, 0)
                rows = self.rows([])
                session = (*rows["sessions"][0][:-1], "running")
                insert_rows(db, "sessions", [session])
                insert_rows(db, "seen", rows["seen"])

    def register(self, db, version, genes, step):
        meta = dict(identity=self.identity, step=step, status="verified", evaluation_set="SI gate")
        registry.register(db, self.root, *strategy(self.sid, version, genes, meta, prefix="live"))

    def state(self):
        step = len(self.history) + 1
        return dict(
            step=step,
            active=self.active,
            version=self.history.version,
            seen=sorted(self.history.seen),
            rng_seed=derive_seed(self.identity["seed"], "si", step),
        )

    def checkpoint(self):
        return self.history.checkpoint(self.state())

    def rows(self, events):
        data = dict(identity=self.identity, state=self.state(), history=events)
        return project(self.run_id, data, self.checkpoint(), model=self.model)

    def restore(self, db):
        row = db.execute("SELECT * FROM sessions WHERE id=?", (self.sid,)).fetchone()
        if (
            row is None
            or row["model"] != self.model
            or db.execute("PRAGMA user_version").fetchone()[0] != 3
        ):
            raise ValueError("Missing SQLite session or identity mismatch")
        if row["identity"] != canonical_json(self.identity):
            raise ValueError("Session identity mismatch")
        for event in iter_events(db, self.sid):
            self.history.append(event)
        expected = (
            *self.rows([])["sessions"][0][:-1],
            "running" if self.can_prepare() else "complete",
        )
        if tuple(row) != expected:
            raise ValueError("Session state or identity mismatch")
        registry.resolve(db, self.root, self.model, row["version"])
        saved = db.execute(
            "SELECT * FROM requests WHERE session_id=? AND step=?", (self.sid, row["next_step"])
        ).fetchone()
        if saved:
            if saved["phase"] == "done" or sha256_hex(saved["payload"]) != saved["digest"]:
                raise ValueError("Pending proposal integrity mismatch")
            event = json.loads(saved["payload"])
            if event["step"] != row["next_step"] or ("response" in event) != (
                saved["phase"] == "response"
            ):
                raise ValueError("Pending proposal phase mismatch")
            if saved["phase"] == "request":
                self.unanswered = event
            else:
                self.pending = event

    def retrieve(self, step, diagnosis, limit, retrieval):
        with registry.connect(self.root) as db:
            return retrieve(db, self.sid, self.identity, step, diagnosis, limit, retrieval)

    def boundary(self, stage):
        """Crash-test hook at the four transaction boundaries."""

    def prepare(self, respond, *, recorded=None):
        if self.pending is not None:
            return True
        if not self.can_prepare():
            return False
        if self.unanswered is None:
            event, menu, rng = self.make_request()
            payload = canonical_json(event)
            request_id = sha256_hex(canonical_json([self.sid, self.checkpoint(), event]))
            with registry.connect(self.root) as db, db:
                db.execute("BEGIN IMMEDIATE")
                db.execute(
                    "INSERT INTO requests VALUES(?,?,?,'request',?,?)",
                    (self.sid, event["step"], request_id, payload, sha256_hex(payload)),
                )
            self.unanswered = event
            self.boundary("request")
            response = respond(event["step"], event["prompt"], tuple(menu), rng)
            self._unsaved_response = self.answer(event, menu, response)
        # Keep a known answer in memory until SQLite confirms its persistence.
        event = self.unanswered
        pending = self._unsaved_response
        if pending is None:
            menu = json.loads(event["prompt"])["menu"]
            response = recorded if recorded is not None else {"error": "response_unknown"}
            pending = self.answer(event, menu, response)
            if recorded is not None:
                self._unsaved_response = pending
        payload = canonical_json(pending)
        with registry.connect(self.root) as db:
            changed = db.execute(
                """UPDATE requests SET phase='response',payload=?,digest=?
                WHERE session_id=? AND step=? AND phase='request' AND digest=?""",
                (
                    payload,
                    sha256_hex(payload),
                    self.sid,
                    event["step"],
                    sha256_hex(canonical_json(event)),
                ),
            )
            if changed.rowcount != 1:
                raise ValueError("Stale request")
        self.unanswered = None
        self._unsaved_response = None
        self.pending = pending
        self.boundary("response")
        return True

    def finish(self):
        event = self.decide()
        prior = self.checkpoint()
        committed = self.history
        self.history = committed.staged({k: v for k, v in event.items() if k != "games"})
        try:
            rows = self.rows([event])
            state = self.state()
            status = "running" if self.can_prepare() else "complete"
            with registry.connect(self.root) as db, db:
                db.execute("BEGIN IMMEDIATE")
                changed = db.execute(
                    """UPDATE requests SET phase='done',payload=NULL
                    WHERE session_id=? AND step=? AND phase='response' AND digest=?""",
                    (self.sid, event["step"], sha256_hex(canonical_json(self.pending))),
                )
                if changed.rowcount != 1:
                    raise ValueError("Stale or changed response")
                if event["decision"] == "accept":
                    self.register(db, state["version"], state["active"], event["step"])
                changed = db.execute(
                    """UPDATE sessions SET version=?,active=?,next_step=?,
                    rng_seed=?,checkpoint=?,status=?
                    WHERE id=? AND checkpoint=? AND status='running'""",
                    (
                        state["version"],
                        canonical_json(state["active"]),
                        state["step"],
                        str(state["rng_seed"]),
                        self.checkpoint(),
                        status,
                        self.sid,
                        prior,
                    ),
                )
                if changed.rowcount != 1:
                    raise ValueError("Stale session")
                for table in ("steps", "step_details", "recalls", "games"):
                    insert_rows(db, table, rows[table])
                if event["candidate"] is not None:
                    db.execute(
                        "INSERT INTO seen VALUES(?,?)",
                        (self.sid, canonical_json(event["candidate"])),
                    )
                db.executemany(
                    """INSERT INTO method_stats VALUES(?,?,?,?)
                    ON CONFLICT(session_id,method) DO UPDATE SET
                    uses=uses+excluded.uses,reward_total=reward_total+excluded.reward_total""",
                    rows["method_stats"],
                )
                self.boundary("before_commit")
        except BaseException:
            self.history = committed
            raise
        self.pending = None
        self.boundary("after_commit")

    def export(self, out):
        with registry.connect(self.root) as db:
            history = history_rows(db, self.sid, games=True)
        out.mkdir(parents=True, exist_ok=False)
        export_history(out, history)


if __name__ == "__main__":
    from si_study import rule_choice

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path)
    parser.add_argument("run_id")
    parser.add_argument("--seed", type=int, default=11)
    parser.add_argument("--resume", action="store_true")
    parser.add_argument("--export", type=Path)
    parser.add_argument("--until", type=int, default=10, choices=range(1, 11))
    args = parser.parse_args()
    identity = contract(args.seed, "B", "offline", dict(recall=0, policy="SI03-v1"))
    run = SQLiteSession(args.root, args.run_id, identity, resume=args.resume)
    while len(run.history) < args.until and run.prepare(rule_choice):
        run.finish()
    if args.export:
        run.export(args.export)
    print(json.dumps(run.state()))
