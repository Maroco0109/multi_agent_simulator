import csv
import json
from collections import Counter
from pathlib import Path

DEMO = Path("docs/demo")
EXPERIMENTS = Path("docs/experiments")


def read_rows(name):
    with (EXPERIMENTS / name).open(encoding="utf-8", newline="") as source:
        return list(csv.DictReader(source))


def demo_data(name):
    return json.loads((DEMO / name).read_text().split(" = ", 1)[1].removesuffix(";\n"))


def test_f11_candidate_and_active_strategies_match_the_validation_record():
    raw = {
        int(row["step"]): row
        for row in read_rows("24-rounds.csv")
        if (row["arm"], row["seed"]) == ("F", "11")
    }
    rounds = {
        row["step"]: row
        for row in demo_data("si07-data.js")["rounds"]
        if (row["arm"], row["seed"]) == ("F", 11)
    }
    for step, expected in ((1, ("accept", 1, 300, 5)), (4, ("terrain_drop", 1, 180, 0))):
        assert (
            raw[step]["decision"],
            int(raw[step]["version"]),
            int(raw[step]["score_delta"]),
            int(raw[step]["escape_delta"]),
        ) == expected
        assert (
            tuple(
                rounds[step][field]
                for field in ("decision", "version", "score_delta", "escape_delta")
            )
            == expected
        )
    assert rounds[1]["parent"] == [30, 3, 20, 0, 0]
    assert rounds[1]["candidate"] == rounds[1]["active"] == rounds[4]["parent"]
    assert rounds[4]["active"] == [35, 3, 20, 0, 0]
    assert rounds[4]["candidate"] == [35, 3, 20, 1, 0]
    assert rounds[9]["decision"] == "accept"
    assert rounds[9]["version"] == 3
    assert rounds[9]["active"] == [35, 3, 30, 0, 0]

    # Terrain scores for this rejection are documented separately from the round totals.
    assert "판당 16.67점이 하락" in (EXPERIMENTS / "26-si-demo.md").read_text()
    summary = (DEMO / "index.html").read_text()
    assert "26-si-demo.md" in summary
    assert "방 지형 6판의 판당 평균 점수 변화는 −16.67점" in summary


def test_adaptive_and_similar_search_tie_on_the_same_final_layouts():
    frozen = json.loads((EXPERIMENTS / "25-frozen.json").read_text())
    strategies = {(row["arm"], row["train_seed"]): row["genes"] for row in frozen["strategies"]}
    games = read_rows("25-games.csv")
    for seed in (11, 22, 33):
        assert strategies["F", seed] == strategies["E", seed]
        paired = {
            arm: {
                (row["suffix"], row["seed"]): (row["score"], row["escaped"])
                for row in games
                if row["arm"] == arm and row["train_seed"] == str(seed)
            }
            for arm in ("E", "F")
        }
        assert len(paired["E"]) == 60
        assert paired["F"] == paired["E"]
    assert strategies["F", 11] == [35, 3, 30, 0, 0]
    result = next(row for row in read_rows("25-paired.csv") if row["pair"] == "F-E")
    assert tuple(int(result[name]) for name in ("wins", "ties", "losses")) == (0, 60, 0)


def test_transport_delivery_counts_and_selected_frames_match_the_paired_evidence():
    episodes = read_rows("42-co07-episodes.csv")
    demo = demo_data("co08-data.js")
    assert demo["seed"] == 605006
    assert set(demo["runs"]) == {"A", "B", "D", "E"}
    runs = demo["runs"]
    for groups, suffix, counts in (
        ("AB", "normal", {(0, 0): 44, (0, 1): 12, (1, 1): 4}),
        ("DE", "dropout", {(0, 0): 48, (1, 0): 1, (1, 1): 11}),
    ):
        pairs = {}
        for group in groups:
            pairs[group] = {
                (row["seed"], row["layout_hash"], row["scheduled_seat"]): int(row["success"])
                for row in episodes
                if row["group"] == group and row["episode"].endswith("-" + suffix)
            }
            selected = next(
                row
                for row in episodes
                if row["group"] == group
                and row["seed"] == "605006"
                and row["episode"].endswith("-" + suffix)
            )
            assert runs[group][-1]["end"] == selected["reason"]
            assert len(runs[group]) == int(selected["ticks"])
        left, right = (pairs[group] for group in groups)
        assert len(left) == 60
        assert left.keys() == right.keys()
        assert Counter((left[key], right[key]) for key in left) == counts

    assert runs["A"][68]["pair"] and runs["B"][68]["pair"]
    assert runs["A"][69]["cargo"] == runs["B"][69]["cargo"] == [16, 1]
    assert runs["A"][70]["cargo"] == [17, 1]
    assert runs["B"][70]["cargo"] == [16, 2]
    assert runs["D"][39]["departed"] == runs["E"][39]["departed"] == ["A"]
    assert ["C", "ASSIGN", "B"] in runs["E"][42]["sent"]
    assert runs["D"][72]["end"] == "DELIVERED"
    assert [step["cargo"] for step in runs["E"][85:89]] == [[15, 3], [16, 3]] * 2
    assert runs["E"][-1]["end"] == "INSUFFICIENT_AGENTS"
