import json

import pytest


@pytest.fixture
def fixture(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import mm_storage_bench as bench
    from si_session import FAILURES

    genes = [30, 3, 20, 0, 0]
    candidate = [35, 3, 20, 0, 0]
    identity = dict(panel="bench", arm="F", seed=11, settings={}, limit=1)
    diagnosis = dict(counts=dict.fromkeys(FAILURES, 0), agents=3, primary=None)
    event = dict(
        step=1,
        parent=genes,
        active=candidate,
        candidate=candidate,
        decision="accept",
        version_before=0,
        version=1,
        method="none",
        reward_total=0,
        prompt=json.dumps({"menu": {"first": candidate}}),
        response={"choice": "first"},
        usage={"inputs": 3},
        recall=[],
        diagnosis=diagnosis,
        summary={},
        games={"train": [dict(suffix="", seed=11)]},
    )
    data = dict(identity=identity, history=[event])
    monkeypatch.setattr(bench, "source", lambda: data)
    return bench, data


def test_storage_comparison_and_compact_recovery(fixture, tmp_path):
    from mm_bench_report import verify_storage

    bench, data = fixture
    n = 11
    states = set()
    for backend in ("json", "sqlite"):
        out = tmp_path / f"storage-{n}-{backend}"
        result = bench.write(out, n, backend, lambda _: None)
        assert result["disk_bytes"] > 0 and result["write_ns"] > 0
        assert result["logical_bytes"] == sum(r["logical_bytes"] for r in result["samples"])
        recovered = bench.resume(out, n, backend)
        states.update((result["state_hash"], recovered["state_hash"]))
    assert len(states) == 1
    assert verify_storage(tmp_path, n) == n
    compact = [
        dict(
            step=i,
            diagnosis=data["history"][0]["diagnosis"],
            candidate=[35, 3, 20, 0, 0],
            decision="accept",
            response={"choice": "first"},
        )
        for i in range(1, n + 1)
    ]
    (tmp_path / "history.json").write_text(json.dumps(compact))
    (tmp_path / "queries.json").write_text(json.dumps(dict(identity=data["identity"])))
    assert bench.prepare_recovery(tmp_path, n)["versions"] == n + 1
    assert bench.recover(tmp_path, n)["steps"] == n


def test_step_references_stay_inside_repeated_block(fixture):
    bench, data = fixture
    first = data["history"][0]
    second = dict(first, step=2, version_before=1, version=2, recall=[1])
    events = list(bench.events([first, second], 4))
    assert [e["version"] for e in events] == [1, 2, 3, 4]
    assert [e["recall"] for e in events] == [[], [1], [], [3]]
    assert second["recall"] == [1]


def test_goals_apply_rss_to_restore_and_compare_peak(fixture):
    from mm_bench_report import MIB, goals

    s = dict(write_ns=5, resume_peak_rss=5)
    storage = {"1000": dict(sqlite=s, json=dict(write_ns=6, resume_peak_rss=7))}
    methods = {
        k: {"p95_ms": v} for k, v in (("recent", 50), ("similar", 500), ("counterexample", 500))
    }
    search = {"100000": dict(sqlite=dict(exact_match=True, methods=methods, extra_rss=256 * MIB))}
    recovery = dict(resume_ns=2_000_000_000, extra_rss=256 * MIB)
    assert all(goals(storage, search, recovery).values())
    recovery["extra_rss"] += 1
    recovery["resume_ns"] += 1
    s["resume_peak_rss"] = 7
    failed = {k for k, v in goals(storage, search, recovery).items() if not v}
    assert failed == {"extra_rss_256_mib", "resume_2s", "resume_peak_decreased"}


def test_resume_recovers_json_lengths_without_inventing_timers(fixture, tmp_path):
    bench, _ = fixture

    def interrupt(step):
        if step == 3:
            raise RuntimeError("simulated pressure")

    full = bench.write(tmp_path / "full", 6, "json", lambda _: None)
    with pytest.raises(RuntimeError, match="pressure"):
        bench.write(tmp_path / "partial", 6, "json", interrupt)
    result = bench.write(tmp_path / "partial", 6, "json", lambda _: None)
    assert result["logical_bytes"] == full["logical_bytes"]
    assert result["state_hash"] == full["state_hash"]
    assert result["write_ns"] is None and result["untimed_rounds"] == 3
    assert result["measured_write_ns"] > 0
    assert [r["logical_bytes"] for r in result["samples"]] == [
        r["logical_bytes"] for r in full["samples"]
    ]
