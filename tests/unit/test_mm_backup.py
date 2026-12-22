import pytest

from mas_sandbox import registry as reg


@pytest.fixture
def archive(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import mm_backup as mm

    monkeypatch.setattr(mm, "reserve", lambda *args: None)
    source = tmp_path / "source"
    with reg.connect(source, create=True) as db:
        db.execute("PRAGMA journal_mode=WAL")
        with db:
            db.execute("BEGIN IMMEDIATE")
            reg.register(db, source, "model", 1, "q", "resume", {}, b"one", reg.sha(b"one"))
        reg.activate(db, source, "model", 1, "test")
        (source / "artifacts" / "orphan").write_bytes(b"unused")
        yield mm, source, tmp_path / "snapshot", tmp_path / "restored"


def test_wal_restore_independent_files(archive):
    mm, source, snapshot, dest = archive
    manifest = mm.backup(source, snapshot)
    assert manifest["artifacts"] == {reg.sha(b"one"): 3}
    with pytest.raises(ValueError, match="Restore"):
        with reg.connect(snapshot):
            pytest.fail()
    dest.mkdir()
    assert mm.restore(snapshot, dest) == manifest
    with reg.connect(dest) as db:
        assert reg.active(db, "model") == 1
        reg.resolve(db, dest, "model", 1).write_bytes(b"bad")
        with pytest.raises(ValueError):
            reg.activate(db, dest, "model", 1, "retry")
    assert mm.verify(snapshot) == manifest
    assert (source / "artifacts" / reg.sha(b"one")).read_bytes() == b"one"


@pytest.mark.parametrize("fault", ["missing", "changed", "link", "database", "manifest", "extra"])
def test_reject_damaged_snapshot(archive, fault):
    mm, source, snapshot, dest = archive
    mm.backup(source, snapshot)
    file = snapshot / "artifacts" / reg.sha(b"one")
    if fault == "missing":
        file.unlink()
    elif fault == "changed":
        file.write_bytes(b"two")
    elif fault == "link":
        file.unlink()
        file.symlink_to(source / "artifacts" / file.name)
    elif fault == "database":
        (snapshot / mm.DB).write_bytes(b"invalid")
    elif fault == "manifest":
        path = snapshot / mm.MANIFEST
        path.write_text(path.read_text().replace(file.name, "../other"))
    else:
        (snapshot / "extra").touch()
    with pytest.raises(ValueError):
        mm.restore(snapshot, dest)
    assert not dest.exists()


def test_copy_failure_and_existing_paths(archive, monkeypatch):
    mm, source, snapshot, dest = archive
    mm.backup(source, snapshot)
    with pytest.raises(FileExistsError):
        mm.restore(snapshot, source)
    with pytest.raises(ValueError):
        mm.backup(source, source / "nested")

    def interrupt(*args):
        raise OSError("interrupted")

    monkeypatch.setattr(mm, "copy_artifacts", interrupt)
    with pytest.raises(OSError, match="interrupted"):
        mm.restore(snapshot, dest)
    assert not dest.exists()
    assert not list(dest.parent.glob(".mm-stage-*"))


def test_reject_corrupt_source(archive):
    mm, source, snapshot, _ = archive
    (source / "artifacts" / reg.sha(b"one")).write_bytes(b"two")
    with pytest.raises(ValueError, match="Artifact mismatch"):
        mm.backup(source, snapshot)
    assert not snapshot.exists()
