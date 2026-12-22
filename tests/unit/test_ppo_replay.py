import json


def test_published_ppo_frames_and_interventions(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import ppo_replay

    result = ppo_replay.build()
    assert result == ppo_replay.OUTPUT.read_text()
    data = json.loads(result.removeprefix("window.PPO_REPLAY = ").removesuffix(";\n"))
    assert [team[-1]["score"] for team in data["teams"]] == [0, 120]
    assert sum(d["override"] for tick in data["decisions"][1] for d in tick if d) == 13
    assert all(not d["override"] for tick in data["decisions"][0] for d in tick if d)
    for frames, decisions in zip(data["teams"], data["decisions"], strict=True):
        assert len(frames) == len(decisions) + 1
