import json

import pytest

from mas_sandbox import registry


@pytest.fixture
def memory(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import mm_recall
    from mm_migrate import import_session, project, upgrade
    from si_session import FAILURES

    identity = dict(arm="F", seed=11, panel="train", settings={"retrieval": "adaptive"}, limit=10)
    state = dict(version=0, step=8, active=[1], seen=[[1]], rng_seed=42)
    history = []
    for step, (count, decision, method, reward) in enumerate(
        [
            (50, "terrain_drop", "none", 0),
            (10, "accept", "recent", 30),
            (11, "accept", "similar", 45),
            (10, "error", "counterexample", 0),
            (50, "lower_score", "recent", 0),
            (10, "accept", "similar", 0),
            (10, "accept", "counterexample", 1000),
        ],
        1,
    ):
        counts = dict.fromkeys(FAILURES, 0)
        counts["unseen"] = count
        history.append(
            dict(
                step=step,
                parent=[1],
                candidate=None if decision == "error" else [2],
                version_before=0,
                version=0,
                active=[1],
                method=method,
                reward_total=reward,
                decision=decision,
                diagnosis=dict(agents=150, primary="unseen", counts=counts),
                response={"choice": str(step)},
                recall=[],
                games={},
                after={"private_score": 123},
            )
        )
    with registry.connect(tmp_path, create=True) as db:
        upgrade(db, tmp_path)
        with db:
            db.execute("BEGIN IMMEDIATE")
            registry.register(
                db, tmp_path, "si:F-11", 0, "strategy", "inference", {}, b"x", registry.sha(b"x")
            )
        for run in ("first", "other"):
            rows = project(run, dict(identity=identity, state=state, history=history), "digest")
            import_session(db, rows)
        db.execute("UPDATE steps SET primary_failure='empty' WHERE session_id='other/F-11'")

        def query(method, step=6, limit=3, **changes):
            return mm_recall.retrieve(
                db,
                "first/F-11",
                dict(identity, **changes),
                step,
                history[1]["diagnosis"],
                limit,
                method,
            )

        yield db, query


@pytest.mark.parametrize(
    "method,ids", [("recent", [3, 4, 5]), ("similar", [2, 3, 4]), ("counterexample", [1, 4, 5])]
)
def test_selection_and_prompt_fields(memory, method, ids):
    db, query = memory
    _, examples = query(method)
    assert [e["step"] for e in examples] == ids
    for example in examples:
        assert set(example) == {"step", "diagnosis", "decision", "response"}
        assert example["diagnosis"]["primary"] == "unseen"
        assert example["response"] == (
            None if example["step"] == 4 else {"choice": str(example["step"])}
        )
    assert query(method, limit=0)[1] == []
    assert query(method, step=1)[1] == []
    db.execute("UPDATE steps SET unseen=10 WHERE step<=5")
    assert [e["step"] for e in query("similar")[1]] == [3, 4, 5]


def test_adaptive_ignores_later_rewards_and_current_totals(memory):
    db, query = memory
    db.execute("UPDATE method_stats SET reward_total=99999 WHERE method='recent'")
    assert [query("adaptive", step=s)[0] for s in range(1, 9)] == [
        "none",
        "recent",
        "similar",
        "counterexample",
        "recent",
        "similar",
        "counterexample",
        "counterexample",
    ]


def test_invalid_scope_and_incompatible_counts(memory):
    db, query = memory
    for change in (dict(seed=22), dict(arm="D"), dict(panel="final"), dict(step=9), dict(limit=4)):
        with pytest.raises(ValueError):
            query("similar", **change)
    db.execute("UPDATE steps SET agents=3 WHERE step=1")
    with pytest.raises(ValueError, match="batch size"):
        query("counterexample")
    db.execute("UPDATE steps SET decision='pending' WHERE step=5")
    assert [e["step"] for e in query("recent")[1]] == [2, 3, 4]


def test_live_sql_retrieval_after_resume(tmp_path, monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import si_session
    from mm_session import SQLiteSession

    def evaluate(genes, cases):
        row = dict.fromkeys(si_session.FAILURES, 0)
        row.update(agents=150, games=30, score=genes[0] * 30, escaped=90)
        return {"": row}, []

    identity = si_session.contract(11, "F", "fixture", dict(recall=3, retrieval="adaptive"))
    run = SQLiteSession(tmp_path, "live", identity, evaluator=evaluate)

    def fail(*args):
        pytest.fail("SQLite retrieval fell back to a Python history scan")

    monkeypatch.setattr(si_session, "recall_examples", fail)
    monkeypatch.setattr(si_session, "adaptive_method", fail)
    for step, method in enumerate(("none", "recent", "similar", "counterexample"), 1):
        assert run.prepare(lambda *_: {"choice": "refuel_earlier"})
        assert run.pending["method"] == method
        examples = json.loads(run.pending["prompt"])["examples"]
        assert [e["step"] for e in examples] == list(range(1, step))
        assert all(e["diagnosis"]["primary"] is None for e in examples)
        run.finish()
        run = SQLiteSession(tmp_path, "live", identity, resume=True, evaluator=evaluate)
