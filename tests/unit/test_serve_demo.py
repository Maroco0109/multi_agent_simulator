import json
from http.client import HTTPConnection
from http.server import HTTPServer
from threading import Thread

import pytest


@pytest.fixture
def site(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import serve_demo

    calls = []
    monkeypatch.setattr(
        serve_demo,
        "simulate",
        lambda seed, scenario: calls.append((seed, scenario)) or {"seed": seed},
    )
    with HTTPServer(("127.0.0.1", 0), serve_demo.DemoHandler) as server:
        thread = Thread(target=server.serve_forever)
        thread.start()
        try:

            def get(path):
                connection = HTTPConnection("127.0.0.1", server.server_port, timeout=5)
                try:
                    connection.request("GET", path)
                    response = connection.getresponse()
                    return response.status, response.read()
                finally:
                    connection.close()

            yield get, calls
        finally:
            server.shutdown()
            thread.join()


def test_match_and_capabilities(site):
    get, calls = site
    assert json.loads(get("/api/capabilities")[1]) == {"simulate": True}
    for seed, scenario in [(0, "loop"), (42, "fork"), (2147483647, "loop")]:
        status, data = get(f"/api/match?seed={seed}&scenario={scenario}")
        assert status == 200
        assert json.loads(data) == {"seed": seed}
    assert calls == [(0, "loop"), (42, "fork"), (2147483647, "loop")]


@pytest.mark.parametrize(
    "query",
    [
        "seed=-1&scenario=loop",
        "seed=2147483648&scenario=loop",
        "seed=1.5&scenario=loop",
        "seed=42&scenario=unknown",
        "seed=42&seed=43&scenario=loop",
        "seed=&scenario=loop",
        "scenario=loop",
        "seed=42&scenario=loop&extra=1",
    ],
)
def test_invalid_requests_do_not_simulate(site, query):
    get, calls = site
    assert get("/api/match?" + query)[0] == 400
    assert calls == []


def test_only_public_files_are_served(site):
    get, _ = site
    assert b"<!doctype html>" in get("/")[1]
    assert get("/index.html")[0] == 200
    assert get("/demo.js")[0] == 200
    for path in ["/../pyproject.toml", "/%2e%2e/pyproject.toml", "/.env", "/docs/"]:
        assert get(path)[0] == 404


@pytest.mark.parametrize("scenario", ["loop", "fork"])
def test_custom_match_reproducible(monkeypatch, scenario):
    monkeypatch.syspath_prepend("scripts")
    from ci_demo import simulate

    match = simulate(42, scenario)
    assert match == simulate(42, scenario)
    left, right = match["teams"]
    assert left[0] == right[0]
    assert match["seed"] == 42 and match["scenario"] == scenario
    for team in (left, right):
        assert 1 < len(team) <= 201
        assert all(agent[-1] != "ACTIVE" for agent in team[-1]["agents"])
