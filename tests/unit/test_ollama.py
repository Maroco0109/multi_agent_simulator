"""Provider contract tests make no real network requests."""

import json

import pytest

from mas_sandbox.policies import ollama


class FakeConnection:
    status = 200
    payload = {
        "done": True,
        "response": '{"choice":"EXIT"}',
        "prompt_eval_count": 10,
        "eval_count": 5,
    }
    error = None
    closed = False

    def __init__(self, host, port, timeout):
        assert (host, port, timeout) == ("127.0.0.1", 11434, 3)
        self.closed = False

    def request(self, method, path, body, headers):
        self.sent = json.loads(body)
        assert (method, path) == ("POST", "/api/generate")
        if self.error:
            raise self.error

    def getresponse(self):
        return self

    def read(self, limit):
        return json.dumps(self.payload).encode()[:limit]

    def close(self):
        self.closed = True


@pytest.fixture
def connection(monkeypatch):
    obj = FakeConnection("127.0.0.1", 11434, 3)
    monkeypatch.setattr(ollama, "HTTPConnection", lambda *a, **kw: obj)
    return obj


def call(model="qwen3.5:9b"):
    return ollama.generate(model, "Choose a goal", ("EXIT", "LOOT"), 3, 32)


def test_schema_tokens_and_thinking(connection):
    assert call() == ("EXIT", 10, 5)
    assert connection.sent["think"] is False
    assert connection.sent["format"]["properties"]["choice"]["enum"] == ["EXIT", "LOOT"]
    assert connection.sent["options"]["num_predict"] == 32
    assert connection.closed
    call("exaone3.5:7.8b")
    assert "think" not in connection.sent


@pytest.mark.parametrize(
    "error,code", [(TimeoutError(), "TIMEOUT"), (ConnectionRefusedError(), "CONNECTION")]
)
def test_transport_failure_is_retryable(connection, error, code):
    connection.error = error
    with pytest.raises(ollama.ModelError) as caught:
        call()
    assert caught.value.code == code and caught.value.retryable
    assert connection.closed


@pytest.mark.parametrize(
    "status,code,retryable",
    [(302, "HTTP_ERROR", False), (404, "HTTP_ERROR", False), (503, "SERVER_ERROR", True)],
)
def test_http_status_never_redirects(connection, status, code, retryable):
    connection.status = status
    with pytest.raises(ollama.ModelError) as caught:
        call()
    assert (caught.value.code, caught.value.retryable) == (code, retryable)
    assert connection.closed


@pytest.mark.parametrize(
    "patch,code",
    [
        ({"response": '{"choice":"UNKNOWN"}'}, "INVALID_CHOICE"),
        ({"response": '{"choice":"EXIT","extra":1}'}, "INVALID_CHOICE"),
        ({"response": "no json"}, "INVALID_JSON"),
        ({"done": False}, "INCOMPLETE_RESPONSE"),
        ({"done_reason": "length"}, "TOKEN_LIMIT"),
        ({"eval_count": True}, "INVALID_USAGE"),
    ],
)
def test_invalid_output(connection, patch, code):
    connection.payload = {**connection.payload, **patch}
    with pytest.raises(ollama.ModelError) as caught:
        call()
    assert caught.value.code == code
    assert not caught.value.retryable


def test_argument_validation_before_transport():
    with pytest.raises(ValueError):
        ollama.generate("external", "p", ("A",), 3, 32)
    with pytest.raises(ValueError):
        ollama.generate(ollama.MODELS[0], "p", (), 3, 32)
    with pytest.raises(ValueError):
        ollama.generate(ollama.MODELS[0], "p", ("A",), True, 32)


def test_response_size_is_bounded(connection):
    connection.payload = {"response": "a" * (ollama.MAX_RESPONSE_BYTES + 1)}
    with pytest.raises(ollama.ModelError, match="RESPONSE_TOO_LARGE"):
        call()
    assert connection.closed


def test_proxy_environment_cannot_change_destination(monkeypatch):
    monkeypatch.setenv("http_proxy", "http://example.invalid")
    calls = []

    def connect(host, port, timeout):
        calls.append((host, port, timeout))
        return FakeConnection(host, port, timeout)

    monkeypatch.setattr(ollama, "HTTPConnection", connect)
    assert call()[0] == "EXIT"
    assert calls == [("127.0.0.1", 11434, 3)]
