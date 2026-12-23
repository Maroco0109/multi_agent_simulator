"""Keep the CO-08 scene buttons aligned with the replay frames checked in CI."""

import json
from pathlib import Path


def test_published_scenes():
    path = Path(__file__).resolve().parents[2] / "docs/demo/co08-data.js"
    data = json.loads(path.read_text().removeprefix("const cooperation = ").rstrip(";\n"))
    runs = data["runs"]
    assert data["seed"] == 605006
    assert {g: len(v) for g, v in runs.items()} == {"A": 100, "B": 73, "D": 73, "E": 100}
    for group in "AB":
        assert runs[group][68]["pair"] == ["C", "B"]
    assert runs["A"][70]["cargo"] == [17, 1]
    assert runs["B"][70]["cargo"] == [16, 2]
    for group in "DE":
        assert runs[group][39]["departed"] == ["A"]
    assert ["C", "ASSIGN", "B"] in runs["E"][42]["sent"]
    assert runs["E"][85]["cargo"] == runs["E"][87]["cargo"] != runs["E"][86]["cargo"]
    for group, frames in runs.items():
        expected = "DELIVERED" if group in "BD" else "INSUFFICIENT_AGENTS"
        assert frames[-1]["end"] == expected
