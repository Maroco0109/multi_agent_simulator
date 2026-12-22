"""MM-07: publish verified SQLite snapshots and restore only to empty locations."""

import argparse
import hashlib
import json
import re
import shutil
import sqlite3
from contextlib import closing, contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory

from mas_sandbox import registry

DB = "registry.sqlite3"
MANIFEST = "manifest.json"
FORMAT = "mas-registry-1"


def digest(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError(f"Missing or unsafe file: {path.name}")
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def readonly(path):
    if path.is_symlink() or not path.is_file():
        raise ValueError("Missing or unsafe registry")
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA foreign_keys=ON")
    return closing(db)


def inventory(db):
    version = db.execute("PRAGMA user_version").fetchone()[0]
    if version not in registry.SUPPORTED_SCHEMAS:
        raise ValueError("Unsupported schema")
    if [r[0] for r in db.execute("PRAGMA integrity_check")] != ["ok"]:
        raise ValueError("SQLite integrity check failed")
    if db.execute("PRAGMA foreign_key_check").fetchone():
        raise ValueError("Broken foreign key")
    files = {}
    for name, size in db.execute("SELECT digest,bytes FROM artifacts ORDER BY digest"):
        if not re.fullmatch("[0-9a-f]{64}", name) or size <= 0:
            raise ValueError("Invalid artifact metadata")
        files[name] = size
    referenced = set()
    for row in db.execute("SELECT * FROM versions"):
        registry.check_version(row)
        referenced.add(row["digest"])
    if referenced != files.keys():
        raise ValueError("Inconsistent artifact references")
    if db.execute("""SELECT 1 FROM activations a JOIN versions v USING(model,version)
                     WHERE v.kind='legacy_q' OR v.capability='unsupported' LIMIT 1""").fetchone():
        raise ValueError("Unsupported activation")
    return version, files


def check_files(root, files):
    directory = root / "artifacts"
    if directory.is_symlink() or not directory.is_dir():
        raise ValueError("Missing or unsafe artifacts directory")
    if {p.name for p in directory.iterdir()} != files.keys():
        raise ValueError("Artifact file set mismatch")
    for name, size in files.items():
        path = directory / name
        if digest(path) != name or path.stat().st_size != size:
            raise ValueError(f"Artifact mismatch: {name}")


def describe(root):
    with readonly(root / DB) as db:
        version, files = inventory(db)
    check_files(root, files)
    return dict(
        format=FORMAT,
        schema=version,
        database=dict(sha256=digest(root / DB), bytes=(root / DB).stat().st_size),
        artifacts=files,
    )


def verify(root):
    if root.is_symlink() or {p.name for p in root.iterdir()} != {DB, MANIFEST, "artifacts"}:
        raise ValueError("Incomplete or unexpected backup contents")
    path = root / MANIFEST
    if path.is_symlink() or not path.is_file():
        raise ValueError("Invalid manifest")
    manifest = json.loads(path.read_text())
    if not isinstance(manifest, dict) or manifest.get("format") != FORMAT:
        raise ValueError("Unsupported backup format")
    if manifest.get("database") != {
        "bytes": (root / DB).stat().st_size,
        "sha256": digest(root / DB),
    }:
        raise ValueError("Database checksum mismatch")
    # Derive paths only from validated DB digests, never from arbitrary manifest entries.
    if describe(root) != manifest:
        raise ValueError("Backup manifest mismatch")
    return manifest


@contextmanager
def staging(source, dest):
    a, b = source.resolve(), dest.resolve()
    if a.is_relative_to(b) or b.is_relative_to(a) or source.is_symlink() or dest.is_symlink():
        raise ValueError("Source and destination must be independent directories")
    if dest.exists() and (not dest.is_dir() or any(dest.iterdir())):
        raise FileExistsError("Destination must be new or empty")
    dest.parent.mkdir(parents=True, exist_ok=True)
    with TemporaryDirectory(dir=dest.parent, prefix=".mm-stage-") as directory:
        stage = Path(directory) / "registry"
        (stage / "artifacts").mkdir(parents=True)
        yield stage
        # POSIX rename refuses to replace a nonempty directory.
        stage.rename(dest)


def reserve(stage, db_bytes, files):
    needed = db_bytes + sum(files.values()) + 2**20
    used = sum(
        p.stat().st_size
        for base in (Path("runs/mm"), Path("runs/mm-backups"))
        for p in base.rglob("*")
        if p.is_file() and not p.is_symlink()
    )
    if used + needed > 2**31 or shutil.disk_usage(stage).free - needed < 20 * 2**30:
        raise RuntimeError("Insufficient backup disk budget")


def copy_artifacts(source, stage, files):
    directory = source / "artifacts"
    if directory.is_symlink():
        raise ValueError("Unsafe artifact directory")
    for name, size in files.items():
        path = directory / name
        if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
            raise ValueError(f"Missing or unsafe artifact: {name}")
        shutil.copyfile(path, stage / "artifacts" / name)


def backup(source, dest):
    with staging(source, dest) as stage:
        # Hold the writer lock on a separate connection during both snapshot and file copy.
        with registry.connect(source) as lock:
            lock.execute("BEGIN IMMEDIATE")
            version, files = inventory(lock)
            size = (
                lock.execute("PRAGMA page_count").fetchone()[0]
                * lock.execute("PRAGMA page_size").fetchone()[0]
            )
            reserve(stage, size, files)
            with readonly(source / DB) as reader, closing(sqlite3.connect(stage / DB)) as target:
                reader.backup(target)
                target.execute("PRAGMA journal_mode=DELETE")
            copy_artifacts(source, stage, files)
        manifest = describe(stage)
        if manifest["schema"] != version or manifest["artifacts"] != files:
            raise ValueError("Snapshot inventory changed")
        (stage / MANIFEST).write_text(json.dumps(manifest, indent=2, sort_keys=True) + "\n")
        return verify(stage)


def restore(source, dest):
    with staging(source, dest) as stage:
        manifest = verify(source)
        files = manifest["artifacts"]
        reserve(stage, manifest["database"]["bytes"], files)
        shutil.copyfile(source / DB, stage / DB)
        copy_artifacts(source, stage, files)
        if describe(stage) != manifest:
            raise ValueError("Restored snapshot mismatch")
        return manifest


if __name__ == "__main__":
    from si_pilot import guard, resources

    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    for operation in (backup, verify, restore):
        command = commands.add_parser(operation.__name__)
        command.add_argument("source", type=Path)
        if operation is not verify:
            command.add_argument("dest", type=Path)
        command.set_defaults(operation=operation)
    args = parser.parse_args()
    initial = resources()
    guard(initial, initial)
    result = (
        args.operation(args.source, args.dest) if hasattr(args, "dest") else verify(args.source)
    )
    print(
        json.dumps(
            dict(
                schema=result["schema"],
                database=result["database"],
                artifacts=len(result["artifacts"]),
                artifact_bytes=sum(result["artifacts"].values()),
            ),
            indent=2,
        )
    )
