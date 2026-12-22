import json

import pytest


@pytest.fixture
def bench(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import mm_search_bench

    return mm_search_bench


def test_replicated_oracle_matches_full_history_and_both_backends(bench, tmp_path):
    counts = dict.fromkeys(bench.FAILURES, 0)
    originals = []
    for step in range(5):
        originals.append(
            dict(
                step=step + 1,
                diagnosis=dict(agents=150, primary="unseen", counts=dict(counts, unseen=step)),
                candidate=None if step == 0 else [30, 3, 20, 0, 0],
                response={"choice": str(step)},
                decision="error" if step == 0 else "terrain_drop",
            )
        )
    identity = dict(arm="F", seed=11)
    built = bench.build(tmp_path, 43, identity, originals)
    assert built["n"] == 43
    data = json.loads((tmp_path / "queries.json").read_text())
    history = json.loads((tmp_path / "history.json").read_text())
    for item in data["queries"]:
        for method in bench.METHODS:
            assert (
                bench.recall_examples(history, item["diagnosis"], 3, method)
                == item["expected"][method]
            )
    for backend in ("json", "sqlite"):
        result = bench.measure(tmp_path, 43, backend)
        assert result["exact_match"]
        assert all(row["samples"] == 300 for row in result["methods"].values())
        assert bool(result["plans"]) == (backend == "sqlite")
    with pytest.raises(ValueError):
        bench.measure(tmp_path, 44, "sqlite")


def test_nearest_rank_percentile(bench):
    assert bench.stats(list(range(1, 101))) == dict(
        median_ms=50.5 / 1e6, p95_ms=95 / 1e6, samples=100
    )
