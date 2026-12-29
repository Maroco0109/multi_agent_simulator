"""LLM-04: deterministic one-case retrieval from a frozen S-only SQLite index."""

import hashlib
import json
import re
import sqlite3
from contextlib import closing
from pathlib import Path

from mas_sandbox.core.canonical import canonical_json
from mas_sandbox.core.cooperation import PolicyInput
from mas_sandbox.core.models import Position

EVENTS = ("cargo", "low_energy", "released")
# Capped scalars give each observation field a bounded contribution to distance.
LIMITS = {
    "energy": 10,
    "cargo_distance": 4,
    "peer_distance": 4,
    "peer_count": 2,
    "supply_distance": 4,
    "supply_count": 8,
    "radio": 20,
    "cargo_report": 1,
    "exit_report": 1,
}
FIELDS = ("sample_id", "episode_id", "layout_hash", "seat", "features", "label")
SCHEMA = 1
MATCH_QUERY = """SELECT sample_id, features, label FROM cases
WHERE json_extract(features, '$.event') = ?
AND json_extract(features, '$.labels') = ?
AND layout_hash != ?"""


def features(view: PolicyInput, event: str, labels: tuple[int, ...]) -> dict:
    """Summarize observable local geometry with Manhattan distances; 4 means far/absent."""

    def distance(points):
        return min(
            (min(3, abs(p.x - view.position.x) + abs(p.y - view.position.y)) for p in points),
            default=4,
        )

    result = dict(
        event=event,
        labels=sorted(labels),
        energy=min(10, max(0, view.energy // 10)),
        cargo_distance=distance([view.cargo] if view.cargo else []),
        peer_distance=distance(p.position for p in view.peers),
        peer_count=min(2, len(view.peers)),
        supply_distance=distance(view.supplies),
        supply_count=min(8, len(view.supplies)),
        radio=min(20, view.messages_left if view.messages_left is not None else 20),
        cargo_report=int(
            any(m.subject == "CARGO" and isinstance(m.target, Position) for m in view.inbox)
        ),
        exit_report=int(
            any(m.subject == "EXIT" and isinstance(m.target, Position) for m in view.inbox)
        ),
    )
    validate_features(result)
    return result


def validate_features(data):
    if not isinstance(data, dict) or set(data) != {"event", "labels", *LIMITS}:
        raise ValueError("invalid retrieval feature fields")
    labels = data["labels"]
    if (
        data["event"] not in EVENTS
        or type(labels) is not list
        or len(labels) < 2
        or any(type(label) is not int or not 0 <= label < 4 for label in labels)
        or labels != sorted(set(labels))
        or labels[0] != 0
    ):
        raise ValueError("invalid retrieval event or mask")
    for name, upper in LIMITS.items():
        if type(data[name]) is not int or not 0 <= data[name] <= upper:
            raise ValueError(f"invalid retrieval feature: {name}")


def validate_cases(cases, panel):
    if any(not re.fullmatch(r"L6-S\d{3}", key) for key in panel):
        raise ValueError("retrieval panel must contain only S episodes")
    seen = set()
    for row in cases:
        if not isinstance(row, dict) or set(row) != set(FIELDS):
            raise ValueError("invalid retrieval case fields")
        if any(type(row[key]) is not str or not row[key] for key in FIELDS[:4]):
            raise ValueError("invalid retrieval case identity")
        approved = panel.get(row["episode_id"])
        if (
            approved is None
            or row["episode_id"] != approved["episode_id"]
            or row["layout_hash"] != approved["layout_hash"]
            or row["seat"] != approved["seat"]
            or approved["departure"] is not None
        ):
            raise ValueError("retrieval case outside S allowlist")
        validate_features(row["features"])
        if type(row["label"]) is not int or row["label"] not in row["features"]["labels"]:
            raise ValueError("masked retrieval label")
        if row["sample_id"] in seen:
            raise ValueError("duplicate retrieval sample")
        seen.add(row["sample_id"])


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def build_index(path, cases, panel):
    """Build a new database in a single transaction; return its SHA-256."""
    path = Path(path).absolute()
    validate_cases(cases, panel)
    cases = sorted(cases, key=lambda row: row["sample_id"])
    if path.resolve() != path:
        raise ValueError("linked retrieval path")
    with path.open("xb"):
        pass
    try:
        with closing(sqlite3.connect(path)) as db, db:
            db.execute(f"PRAGMA user_version={SCHEMA}")
            db.execute(
                """CREATE TABLE cases (
                    sample_id TEXT PRIMARY KEY,
                    episode_id TEXT NOT NULL,
                    layout_hash TEXT NOT NULL,
                    seat TEXT NOT NULL,
                    features TEXT NOT NULL,
                    label INTEGER NOT NULL
                ) WITHOUT ROWID"""
            )
            db.execute(
                """CREATE INDEX cases_event_mask
                  ON cases(json_extract(features, '$.event'),
                           json_extract(features, '$.labels'))"""
            )
            db.executemany(
                "INSERT INTO cases VALUES (?,?,?,?,?,?)",
                (
                    (
                        row["sample_id"],
                        row["episode_id"],
                        row["layout_hash"],
                        row["seat"],
                        canonical_json(row["features"]),
                        row["label"],
                    )
                    for row in cases
                ),
            )
    except Exception:
        path.unlink()
        raise
    return sha256(path)


def distance(query, candidate):
    """Mean-normalized L1 (integer weights derived from each field's range)."""
    # Integer arithmetic ensures reproducible ordering, including exact ties.
    return sum(abs(query[key] - candidate[key]) * (40 // upper) for key, upper in LIMITS.items())


class Index:
    """Verified snapshot opened with SQLite read-only and immutable URI flags."""

    def __init__(self, path, panel, expected_sha256):
        self.path = Path(path).absolute()
        self.panel = panel
        self.expected_sha256 = expected_sha256
        self.db = None

    def __enter__(self):
        if (
            self.path.resolve() != self.path
            or not self.path.is_file()
            or any(
                Path(str(self.path) + suffix).exists() for suffix in ("-journal", "-wal", "-shm")
            )
            or sha256(self.path) != self.expected_sha256
        ):
            raise ValueError("retrieval snapshot checksum or path mismatch")
        self.db = sqlite3.connect(self.path.as_uri() + "?mode=ro&immutable=1", uri=True)
        self.db.row_factory = sqlite3.Row
        try:
            if self.db.execute("PRAGMA user_version").fetchone()[0] != SCHEMA:
                raise ValueError("invalid retrieval schema")
            if self.db.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("retrieval SQLite integrity failure")
            validate_cases(self.cases(), self.panel)
        except Exception:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_):
        if self.db is not None:
            self.db.close()
            self.db = None

    def cases(self):
        """Audit-only access to all rows in immutable sample ID order."""
        if self.db is None:
            raise ValueError("retrieval index closed")
        result = []
        for stored in self.db.execute("SELECT * FROM cases ORDER BY sample_id"):
            row = dict(stored)
            row["features"] = json.loads(row["features"])
            result.append(row)
        return result

    def lookup(self, features, *, exclude_layout):
        """Return at most one case with the same event and legal menu."""
        validate_features(features)
        if self.db is None:
            raise ValueError("retrieval index closed")
        eligible = (
            dict(
                sample_id=row["sample_id"], features=json.loads(row["features"]), label=row["label"]
            )
            for row in self.db.execute(
                MATCH_QUERY, (features["event"], canonical_json(features["labels"]), exclude_layout)
            )
        )
        best = min(
            eligible,
            key=lambda row: (distance(features, row["features"]), row["sample_id"]),
            default=None,
        )
        return None if best is None else dict(features=best["features"], label=best["label"])
