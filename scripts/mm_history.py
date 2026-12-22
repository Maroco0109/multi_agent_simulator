"""Bounded SQLite history view and incremental v3 checkpoint verification."""

import hashlib
import json
from collections.abc import Sequence
from copy import copy

from mm_migrate import search_fields

from mas_sandbox import registry
from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.rl.evolution import DEFAULT


def events(db, sid, first=1, last=2**63 - 1):
    """Merge two ordered cursors without issuing a query per decision."""
    params = (sid, first, last)
    refs = db.execute(
        """SELECT step,position,prior_step FROM recalls
            WHERE session_id=? AND step BETWEEN ? AND ? ORDER BY step,position""",
        params,
    )
    ref = next(refs, None)
    session = db.execute("SELECT identity FROM sessions WHERE id=?", (sid,)).fetchone()
    if session is None:
        return
    default_method = json.loads(session[0])["settings"].get("retrieval", "none")
    for row in db.execute(
        """SELECT s.step,d.payload,s.candidate IS NOT NULL,
                  s.agents,s.unseen,s.seen_exhausted,s.lost_agents,s.empty,s.collided,
                  s.primary_failure,s.method,s.decision,s.reward_total
            FROM steps s LEFT JOIN step_details d USING(session_id,step)
            WHERE s.session_id=? AND s.step BETWEEN ? AND ? ORDER BY s.step""",
        params,
    ):
        step, payload = row[:2]
        if payload is None:
            raise ValueError("Missing step detail")
        event = json.loads(payload)
        if event.get("step") != step or "recall" in event:
            raise ValueError("Step identity mismatch")
        if row[2] != (event["candidate"] is not None) or row[3:] != search_fields(
            event, default_method
        ):
            raise ValueError(f"Search projection mismatch at step {step}")
        recall = []
        while ref and ref[0] == step:
            if ref[1] != len(recall):
                raise ValueError("Recall position mismatch")
            recall.append(ref[2])
            ref = next(refs, None)
        event["recall"] = recall
        yield event
    if ref:
        raise ValueError("Orphan recall")


class SessionHistory(Sequence):
    """Only the three latest decisions are needed for the consecutive-error rule."""

    def __init__(self, root, sid, identity):
        self.root, self.sid = root, sid
        self.count = 0
        self.tail = []
        self.seen = {DEFAULT}
        self.version = 0
        # Preserve canonical_json([identity, history, state]) byte for byte.
        self.prefix = hashlib.sha256(("[" + canonical_json(identity) + ",[").encode("ascii"))

    def __len__(self):
        return self.count

    def __iter__(self):
        if self.count == len(self.tail):
            yield from self.tail
        else:
            with registry.connect(self.root) as db:
                yield from events(db, self.sid, 1, self.count)

    def __getitem__(self, key):
        indices = range(self.count)[key]
        offset = self.count - len(self.tail)
        if isinstance(key, slice):
            if not indices:
                return []
            if min(indices[0], indices[-1]) >= offset:
                return [self.tail[i - offset] for i in indices]
            first, last = sorted((indices[0], indices[-1]))
            with registry.connect(self.root) as db:
                selected = [
                    event
                    for event in events(db, self.sid, first + 1, last + 1)
                    if event["step"] - 1 in indices
                ]
            if indices.step < 0:
                selected.reverse()
            return selected
        if indices >= offset:
            return self.tail[indices - offset]
        with registry.connect(self.root) as db:
            row = next(events(db, self.sid, indices + 1, indices + 1), None)
            if row is None:
                raise ValueError("Missing step detail")
            return row

    def __eq__(self, other):
        return list(self) == other if isinstance(other, list) else NotImplemented

    def append(self, event):
        if event["step"] != self.count + 1:
            raise ValueError("Nonconsecutive session history")
        if self.count:
            self.prefix.update(b",")
        self.prefix.update(canonical_json(event).encode("ascii"))
        self.count += 1
        self.version += event["decision"] == "accept"
        if event["candidate"] is not None:
            self.seen.add(tuple(event["candidate"]))
        self.tail = self.tail[-2:] + [event]

    def staged(self, event):
        """Leave the committed state intact if any write fails."""
        staged = copy(self)
        staged.prefix = self.prefix.copy()
        staged.seen = self.seen.copy()
        staged.append(event)
        return staged

    def checkpoint(self, state):
        digest = self.prefix.copy()
        digest.update(("]," + canonical_json(state) + "]").encode("ascii"))
        return digest.hexdigest()
