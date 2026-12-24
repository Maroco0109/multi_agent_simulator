"""Saved-logit audits with a synthetic two-direction menu."""

from itertools import product
from types import SimpleNamespace

import pytest


@pytest.fixture
def module(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_debias_audit

    return llm_debias_audit


def fixture_grid(mode):
    labels = (0, 2)
    logits = (0.0, 8.0, 0.0, 0.0)
    grid = {(r, s, o): f"{r}{s}{o}" for r, s, o in product(range(4), range(4), range(2))}
    records = {}
    prompts = {}
    for (rotation, shift, _), key in grid.items():
        mask = tuple(sorted((d + rotation + shift) % 4 for d in labels))
        scores = (
            logits
            if mode == "digit"
            else [8.0 if d == (rotation + shift) % 4 else 0.0 for d in range(4)]
        )
        records[key] = dict(prompt_hash=key, labels=list(mask), logits=scores, tokens=[51])
        prompts[key] = SimpleNamespace(labels=mask)
    row = dict(
        episode_id="fixture",
        branch=0,
        tick=10,
        decision=dict(records["000"], draw=0.1, label=0),
    )
    return [row], prompts, {"000": grid}, records


@pytest.mark.parametrize("mode", ["digit", "physical"])
def test_cyclic_projection_preserves_masks_and_distinguishes_preferences(module, mode):
    rows, _, grids, records = fixture_grid(mode)
    case, error, raw_tv, cycle_tv = module.cycle_case(rows[0], grids["000"], records)
    assert error < 1e-12
    assert len(case["cells"]) == 32
    for cell in case["cells"]:
        offset = cell["rotation"] + cell["shift"]
        expected = sorted((d + offset) % 4 for d in (0, 2))
        assert [d for d, p in enumerate(cell["probabilities"]) if p > 0] == expected
    assert module.summarize([case])["aligned_tv_pp"]["shift"] == pytest.approx(0.0)
    if mode == "digit":
        assert cycle_tv == pytest.approx(0.0)
    else:
        assert cycle_tv == pytest.approx(raw_tv)
        assert cycle_tv > 0.49


@pytest.fixture
def source(module, monkeypatch):
    rows, prompts, grids, records = fixture_grid("digit")
    run = {
        "metrics": {"M3": {"sha256": module.M3_SHA256}},
        "contract": dict(
            schema="llm062.v1",
            source=module.SOURCE_DIGEST,
            adapter=module.ADAPTER,
            inputs={"scripts": "unchanged"},
            grid=module.digest(sorted(prompts)),
            coverage=dict(layouts=1, cases=1, originals=1, prompts=32, cells=32),
            bootstrap_seed=42,
            bootstrap_draws=5000,
        ),
        "results": {"M3": module.analyze("M3", rows, prompts, grids, records)},
    }
    monkeypatch.setattr(module, "read", lambda path: run if path.name == "run.json" else records)
    monkeypatch.setattr(
        module,
        "fingerprints",
        lambda folder, names: (
            {"M3.json": module.M3_SHA256} if names == ["M3.json"] else {"scripts": "unchanged"}
        ),
    )
    monkeypatch.setattr(module, "dataset", lambda _: (rows, prompts, grids))
    return run, records


def test_loads_and_recomputes_expected_audit(module, source):
    result = module.audit()
    assert result["raw"] == source[0]["results"]["M3"]
    assert result["cycle"]["cases"] == result["cycle"]["layouts"] == 1
    assert result["cycle"]["cells"] == 32
    assert result["max_shift_error"] < 1e-12
    assert result["original_tv_from_uniform_pp"] == pytest.approx(dict(raw=0, cycle=0))


@pytest.mark.parametrize(
    "corrupt,error",
    [
        (lambda run, _: run["metrics"]["M3"].update(sha256="tampered"), "M3 logits"),
        (lambda run, _: run["contract"].update(grid="tampered"), "contract"),
        (lambda run, _: run["results"]["M3"].update(layouts=12), "statistics"),
        (lambda _, records: records["101"].update(labels=[0, 1]), "mask"),
    ],
)
def test_rejects_corrupt_inputs(module, source, corrupt, error):
    corrupt(*source)
    with pytest.raises(ValueError, match=error):
        module.audit()
