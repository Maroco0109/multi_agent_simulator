import sqlite3
from contextlib import closing

import pytest

from mas_sandbox import registry


@pytest.fixture
def memory(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import mm_migrate as m

    with registry.connect(tmp_path, create=True) as db:
        with db:
            db.execute("BEGIN IMMEDIATE")
            registry.register(
                db, tmp_path, "si:F-11", 0, "strategy", "inference", {}, b"x", registry.sha(b"x")
            )
        m.upgrade(db, tmp_path)
        yield m, db


def sample(m):
    identity = dict(arm="F", seed=11, panel="gate", settings={}, limit=10)
    state = dict(version=0, step=3, active=[1], seen=[[1], [2]], rng_seed=2**64 - 1)
    event = dict(
        parent=[1],
        candidate=[2],
        active=[1],
        version_before=0,
        version=0,
        diagnosis=dict(agents=10, counts=dict.fromkeys(m.FAILURES, 1), primary="empty"),
        decision="terrain_drop",
        reward_total=0,
        games={"train": [dict(suffix="", seed=1, score=20)]},
    )
    history = [
        dict(event, step=1, recall=[], method="none"),
        dict(event, step=2, recall=[1], method="recent"),
    ]
    return m.project("si-05", dict(identity=identity, state=state, history=history), "digest")


def test_upgrade_preserves_registry_and_backup(memory, tmp_path):
    m, db = memory
    m.upgrade(db, tmp_path)
    (backup,) = tmp_path.glob("before-mm03-*.sqlite3")
    with closing(sqlite3.connect(backup)) as old:
        assert old.execute("PRAGMA user_version").fetchone()[0] == 1
        assert old.execute("SELECT count(*) FROM versions").fetchone()[0] == 1
    assert db.execute("PRAGMA user_version").fetchone()[0] == 2
    assert registry.resolve(db, tmp_path, "si:F-11", 0).read_bytes() == b"x"


def test_retry_detects_corrupt_rows(memory):
    m, db = memory
    rows = sample(m)
    m.import_session(db, rows)
    before = db.total_changes
    m.import_session(db, rows)
    assert db.total_changes == before
    assert db.execute("SELECT rng_seed FROM sessions").fetchone()[0] == str(2**64 - 1)
    assert tuple(db.execute("SELECT method,uses,reward_total FROM method_stats").fetchone()) == (
        "recent",
        1,
        0,
    )
    db.execute("UPDATE steps SET reward_total=42")
    with pytest.raises(ValueError, match="conflict"):
        m.import_session(db, rows)


def test_interruption_rolls_back_partial_session(memory):
    m, db = memory
    db.execute("""CREATE TEMP TRIGGER stop BEFORE INSERT ON games
                  BEGIN SELECT RAISE(ABORT,'interrupted'); END""")
    with pytest.raises(sqlite3.IntegrityError, match="interrupted"):
        m.import_session(db, sample(m))
    assert db.execute("SELECT count(*) FROM sessions").fetchone()[0] == 0
    db.execute("DROP TRIGGER stop")
    m.import_session(db, sample(m))
    assert db.execute("SELECT count(*) FROM games").fetchone()[0] == 2
    assert db.execute("PRAGMA foreign_key_check").fetchall() == []


@pytest.mark.parametrize("ref", [(1, 0, 2), (2, 1, 2), (2, 1, 1), (2, 1, 0)])
def test_invalid_recall_rejected(memory, ref):
    m, db = memory
    m.import_session(db, sample(m))
    with pytest.raises(sqlite3.IntegrityError):
        db.execute("INSERT INTO recalls VALUES ('si-05/F-11',?,?,?)", ref)


def test_game_identity_and_role(memory):
    m, db = memory
    m.import_session(db, sample(m))
    for role in ["final", "train"]:
        with pytest.raises(sqlite3.IntegrityError):
            db.execute("INSERT INTO games VALUES ('si-05/F-11',1,?,1,'',1,'{}')", (role,))
