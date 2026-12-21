import json

import pytest

from mas_sandbox.rl.si_diagnostics import COUNTERS


@pytest.fixture
def compare(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import si_compare

    return si_compare


def test_aggregate_rejects_other_cases_and_impossible_counts(compare):
    r = dict.fromkeys(COUNTERS, 0)
    r.update(suffix="", seed=11, games=1, agents=3, unseen=3, exhausted=3)
    assert compare.aggregate([r], (("", 11),))[""]["agents"] == 3
    with pytest.raises(ValueError, match="leakage"):
        compare.aggregate([r], (("", 12),))
    with pytest.raises(ValueError, match="Impossible"):
        compare.aggregate([{**r, "escaped": 1}], (("", 11),))


@pytest.mark.parametrize("arm", ["C", "D", "E"])
def test_offline_error_session_and_changed_export(compare, tmp_path, monkeypatch, arm):
    import si_session

    seed = 11

    def measure(genes, cases):
        rows = []
        for suffix, n in cases:
            row = dict.fromkeys(COUNTERS, 0)
            row.update(suffix=suffix, seed=n, games=1, agents=3, unseen=3, exhausted=3)
            rows.append(row)
        return compare.aggregate(rows, cases), rows

    monkeypatch.setattr(si_session, "measure", measure)
    baseline, _ = measure(None, compare.si_maps.GATE)
    out = tmp_path / f"{arm}-11"
    settings = {"recall": 0, "instruction": compare.INSTRUCTION}
    if arm in compare.RETRIEVAL:
        settings.update(recall=3, retrieval=compare.RETRIEVAL[arm])
    run = si_session.Session(
        out,
        si_session.contract(seed, arm, "fixture", settings),
    )
    for _ in range(3):
        assert run.prepare(lambda *_: ({"error": "TIMEOUT"}, {"elapsed_ms": 30000}))
        run.finish()
    run.export()
    rounds, summary = compare.verify_session(out, arm, seed, baseline)
    assert len(rounds) == 3 and summary["errors"] == 3
    assert summary["score_delta"] == 0
    rows = [json.loads(line) for line in (out / "history.jsonl").read_text().splitlines()]
    rows[0]["version"] = 1
    (out / "history.jsonl").write_text("\n".join(json.dumps(r) for r in rows))
    with pytest.raises(ValueError, match="mismatch"):
        compare.verify_session(out, arm, seed, baseline)

    # Even consistent exports and a fresh digest cannot legitimize a future example.
    run.history[0]["recall"] = [2]
    run.save()
    run.export()
    with pytest.raises(ValueError, match="mismatch"):
        compare.verify_session(out, arm, seed, baseline)
