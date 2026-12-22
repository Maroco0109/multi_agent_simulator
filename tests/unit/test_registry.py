import sqlite3

import pytest

from mas_sandbox import registry as reg


@pytest.fixture
def db(tmp_path):
    with reg.connect(tmp_path, create=True) as connection:
        yield connection


def add(db, root, version=1, payload=b"one", kind="q", parent=None):
    with db:
        db.execute("BEGIN IMMEDIATE")
        reg.register(
            db,
            root,
            "model",
            version,
            kind,
            "unsupported" if kind == "legacy_q" else "resume",
            {"seed": 11},
            payload,
            reg.sha(payload),
            parent,
        )


def test_shared_artifact_and_persistent_rollback(db, tmp_path):
    add(db, tmp_path)
    add(db, tmp_path)
    add(db, tmp_path, 2, parent=1)
    assert len(list((tmp_path / "artifacts").iterdir())) == 1
    for version in [2, 1, 2, 2]:
        reg.activate(db, tmp_path, "model", version, "switch")
    with reg.connect(tmp_path) as other:
        assert reg.active(other, "model") == 2
        assert [
            tuple(r) for r in other.execute("SELECT previous,version FROM activations ORDER BY id")
        ] == [(None, 2), (2, 1), (1, 2)]
    with pytest.raises(ValueError, match="Immutable"):
        add(db, tmp_path, payload=b"other")
    assert not any(reg.audit(db, tmp_path).values())


def test_orphan_after_failed_registration_can_be_reused(db, tmp_path):
    with pytest.raises(sqlite3.IntegrityError):
        add(db, tmp_path, 2, parent=1)
    assert reg.audit(db, tmp_path)["orphan"] == [reg.sha(b"one")]
    add(db, tmp_path)
    assert not any(reg.audit(db, tmp_path).values())


@pytest.mark.parametrize("fault", ["missing", "corrupt", "metadata", "unknown", "reason"])
def test_failed_switch_preserves_pointer(db, tmp_path, fault):
    add(db, tmp_path)
    add(db, tmp_path, 2, b"two", parent=1)
    reg.activate(db, tmp_path, "model", 1, "initial")
    path = reg.resolve(db, tmp_path, "model", 2)
    if fault == "missing":
        path.unlink()
    elif fault == "corrupt":
        path.write_bytes(b"bad")
        with pytest.raises(ValueError, match="Corrupt"):
            add(db, tmp_path, 2, b"two", parent=1)
        assert path.read_bytes() == b"bad"
    elif fault == "metadata":
        db.execute("UPDATE versions SET metadata='{}' WHERE version=2")
    if fault in ("missing", "corrupt"):
        assert reg.audit(db, tmp_path)[fault] == [path.name]
    with pytest.raises((FileNotFoundError, ValueError)):
        reg.activate(
            db,
            tmp_path,
            "model",
            9 if fault == "unknown" else 2,
            " " if fault == "reason" else "try",
        )
    assert reg.active(db, "model") == 1


def test_quarantine_and_unknown_schema(db, tmp_path):
    add(db, tmp_path, kind="legacy_q")
    with pytest.raises(ValueError, match="Unsupported"):
        reg.activate(db, tmp_path, "model", 1, "try")
    assert reg.active(db, "model") is None
    db.execute("PRAGMA user_version=4")
    with pytest.raises(ValueError, match="schema"), reg.connect(tmp_path, create=True):
        pass


@pytest.mark.parametrize("create", [False, True])
def test_database_symlink_rejected(tmp_path, create):
    original = tmp_path / "original"
    with reg.connect(original, create=True) as db:
        add(db, original)
    root = tmp_path / "linked"
    root.mkdir()
    (root / "registry.sqlite3").symlink_to(original / "registry.sqlite3")
    before = (original / "registry.sqlite3").read_bytes()
    with pytest.raises(ValueError, match="symlink"), reg.connect(root, create=create):
        pass
    assert (original / "registry.sqlite3").read_bytes() == before


@pytest.mark.parametrize("operation", ["store", "resolve", "audit", "activate"])
def test_artifact_directory_symlink_rejected(db, tmp_path, operation):
    add(db, tmp_path)
    reg.activate(db, tmp_path, "model", 1, "initial")
    directory = tmp_path / "artifacts"
    external = tmp_path / "external"
    directory.rename(external)
    directory.symlink_to(external, target_is_directory=True)
    with pytest.raises(ValueError, match="symlink"):
        if operation == "store":
            reg.store(tmp_path, b"two", reg.sha(b"two"))
        elif operation == "resolve":
            reg.resolve(db, tmp_path, "model", 1)
        elif operation == "audit":
            reg.audit(db, tmp_path)
        else:
            reg.activate(db, tmp_path, "model", 1, "retry")
    assert list(external.iterdir()) == [external / reg.sha(b"one")]
    assert reg.active(db, "model") == 1
