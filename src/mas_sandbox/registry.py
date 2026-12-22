"""Single-writer, content-addressed local model registry (MM-02)."""

import hashlib
import json
import os
import sqlite3
from collections.abc import Iterator
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import Any

SUPPORTED_SCHEMAS = (1, 2, 3)

SCHEMA = """
BEGIN IMMEDIATE;
CREATE TABLE artifacts (
    digest TEXT PRIMARY KEY CHECK(length(digest)=64),
    bytes INTEGER NOT NULL CHECK(bytes>0)
) STRICT;
CREATE TABLE versions (
    model TEXT NOT NULL,
    version INTEGER NOT NULL CHECK(version>=0),
    parent INTEGER CHECK(parent<version),
    kind TEXT NOT NULL CHECK(kind IN ('q','ppo','strategy','legacy_q')),
    digest TEXT NOT NULL REFERENCES artifacts,
    capability TEXT NOT NULL CHECK(capability IN ('inference','resume','unsupported')),
    metadata TEXT NOT NULL,
    fingerprint TEXT NOT NULL,
    PRIMARY KEY(model,version),
    FOREIGN KEY(model,parent) REFERENCES versions(model,version)
) STRICT;
CREATE TABLE activations (
    id INTEGER PRIMARY KEY,
    model TEXT NOT NULL,
    previous INTEGER,
    version INTEGER NOT NULL,
    reason TEXT NOT NULL CHECK(length(trim(reason))>0),
    created TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY(model,previous) REFERENCES versions(model,version),
    FOREIGN KEY(model,version) REFERENCES versions(model,version)
) STRICT;
CREATE INDEX activation_history ON activations(model,id);
PRAGMA user_version=1;
COMMIT;
"""


def sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


@contextmanager
def connect(root: Path, *, create: bool = False) -> Iterator[sqlite3.Connection]:
    if (root / "manifest.json").exists():
        raise ValueError("Restore the backup to a separate registry before use")
    path = root / "registry.sqlite3"
    if path.is_symlink():
        raise ValueError("Registry database cannot be a symlink")
    if create:
        root.mkdir(parents=True, exist_ok=True)
    elif not path.is_file():
        raise FileNotFoundError(path)
    with closing(sqlite3.connect(path, isolation_level=None)) as db:
        db.row_factory = sqlite3.Row
        db.execute("PRAGMA foreign_keys=ON")
        version = db.execute("PRAGMA user_version").fetchone()[0]
        if create and version == 0 and not db.execute("SELECT 1 FROM sqlite_master").fetchone():
            db.executescript(SCHEMA)
        elif version not in SUPPORTED_SCHEMAS:
            raise ValueError(f"Unsupported registry schema {version}")
        yield db


def _artifact_directory(root: Path) -> Path:
    directory = root / "artifacts"
    if directory.is_symlink():
        raise ValueError("Artifact directory cannot be a symlink")
    return directory


def store(root: Path, payload: bytes, expected: str) -> Path:
    """Publish only complete bytes. Never replace a referenced file."""
    if not payload or sha(payload) != expected:
        raise ValueError("Artifact digest mismatch")
    directory = _artifact_directory(root)
    directory.mkdir(exist_ok=True)
    target = directory / expected
    if not target.exists():
        with NamedTemporaryFile(dir=directory) as tmp:
            tmp.write(payload)
            tmp.flush()
            os.fsync(tmp.fileno())
            if sha(Path(tmp.name).read_bytes()) != expected:
                raise ValueError("Staged artifact mismatch")
            os.link(tmp.name, target)
    if target.is_symlink() or sha(target.read_bytes()) != expected:
        raise ValueError("Corrupt existing artifact")
    return target


def register(
    db: sqlite3.Connection,
    root: Path,
    model: str,
    version: int,
    kind: str,
    capability: str,
    metadata: dict[str, Any],
    payload: bytes,
    expected: str,
    parent: int | None = None,
) -> None:
    if not db.in_transaction:
        raise RuntimeError("Registration requires an explicit transaction")
    info = json.dumps(metadata, sort_keys=True, allow_nan=False)
    fields = (model, version, parent, kind, expected, capability, info)
    fingerprint = sha(json.dumps(fields).encode())
    existing = db.execute(
        "SELECT * FROM versions WHERE model=? AND version=?", (model, version)
    ).fetchone()
    if existing and tuple(existing) != (*fields, fingerprint):
        raise ValueError(f"Immutable version conflict: {model} v{version}")
    store(root, payload, expected)
    db.execute(
        "INSERT INTO artifacts VALUES (?,?) ON CONFLICT DO NOTHING", (expected, len(payload))
    )
    if not existing:
        db.execute("INSERT INTO versions VALUES (?,?,?,?,?,?,?,?)", (*fields, fingerprint))


def check_version(row: sqlite3.Row) -> None:
    if sha(json.dumps(tuple(row)[:-1]).encode()) != row["fingerprint"]:
        raise ValueError("Version metadata mismatch")


def resolve(db: sqlite3.Connection, root: Path, model: str, version: int) -> Path:
    row = db.execute(
        "SELECT * FROM versions WHERE model=? AND version=?", (model, version)
    ).fetchone()
    if row is None:
        raise ValueError("Unknown model version")
    check_version(row)
    if row["capability"] == "unsupported" or row["kind"] == "legacy_q":
        raise ValueError("Unsupported checkpoint")
    directory = _artifact_directory(root)
    target = directory / str(row["digest"])
    if target.is_symlink() or sha(target.read_bytes()) != row["digest"]:
        raise ValueError("Artifact digest mismatch")
    return target


def active(db: sqlite3.Connection, model: str) -> int | None:
    row = db.execute(
        "SELECT version FROM activations WHERE model=? ORDER BY id DESC LIMIT 1", (model,)
    ).fetchone()
    return int(row[0]) if row else None


def activate(db: sqlite3.Connection, root: Path, model: str, version: int, reason: str) -> None:
    if not reason.strip():
        raise ValueError("Activation reason required")
    with db:
        db.execute("BEGIN IMMEDIATE")
        resolve(db, root, model, version)
        previous = active(db, model)
        if previous != version:
            db.execute(
                "INSERT INTO activations(model,previous,version,reason) VALUES(?,?,?,?)",
                (model, previous, version, reason),
            )


def audit(db: sqlite3.Connection, root: Path) -> dict[str, list[str]]:
    known = {r["digest"]: r["bytes"] for r in db.execute("SELECT * FROM artifacts")}
    directory = _artifact_directory(root)
    files = {p.name: p for p in directory.glob("*")}
    return dict(
        missing=sorted(known.keys() - files.keys()),
        orphan=sorted(files.keys() - known.keys()),
        corrupt=sorted(
            k
            for k in known.keys() & files.keys()
            if files[k].is_symlink()
            or not files[k].is_file()
            or files[k].stat().st_size != known[k]
            or sha(files[k].read_bytes()) != k
        ),
    )
