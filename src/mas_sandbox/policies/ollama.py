"""Bounded requests to the local Ollama server, with structured choice validation."""

import json
from http.client import HTTPConnection, HTTPException

MODELS = ("exaone3.5:7.8b", "qwen3.5:9b", "gemma4:12b", "gemma3:12b")
MAX_RESPONSE_BYTES = 262144


class ModelError(Exception):
    """Stable failure code for policy telemetry and explicit retry decisions."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code
        self.retryable = code in ("TIMEOUT", "CONNECTION", "SERVER_ERROR")


def generate(
    model: str, prompt: str, choices: tuple[str, ...], timeout: int, max_tokens: int
) -> tuple[str, int, int]:
    if model not in MODELS:
        raise ValueError("Unsupported local model")
    if not choices or any(not isinstance(c, str) or not c for c in choices):
        raise ValueError("Nonempty string choices required")
    if len(set(choices)) != len(choices):
        raise ValueError("Duplicate choices")
    if type(timeout) is not int or timeout <= 0:
        raise ValueError("Positive integer timeout required")
    if type(max_tokens) is not int or max_tokens <= 0:
        raise ValueError("Positive integer max_tokens required")
    payload: dict[str, object] = {
        "model": model,
        "prompt": prompt,
        "stream": False,
        "format": {
            "type": "object",
            "properties": {"choice": {"type": "string", "enum": list(choices)}},
            "required": ["choice"],
            "additionalProperties": False,
        },
        "options": {"temperature": 0, "seed": 42, "num_ctx": 2048, "num_predict": max_tokens},
        "keep_alive": "1m",
    }
    if model.startswith(("qwen", "gemma4")):
        payload["think"] = False
    # HTTPConnection ignores proxy environment variables and never follows redirects.
    connection = HTTPConnection("127.0.0.1", 11434, timeout=timeout)
    try:
        connection.request(
            "POST",
            "/api/generate",
            json.dumps(payload).encode(),
            {"Content-Type": "application/json"},
        )
        response = connection.getresponse()
        if response.status != 200:
            code = "SERVER_ERROR" if response.status >= 500 else "HTTP_ERROR"
            raise ModelError(code)
        raw = response.read(MAX_RESPONSE_BYTES + 1)
        if len(raw) > MAX_RESPONSE_BYTES:
            raise ModelError("RESPONSE_TOO_LARGE")
    except TimeoutError as error:
        raise ModelError("TIMEOUT") from error
    except (OSError, HTTPException) as error:
        raise ModelError("CONNECTION") from error
    finally:
        connection.close()
    try:
        result = json.loads(raw)
        if not isinstance(result, dict) or result.get("done") is not True:
            raise ModelError("INCOMPLETE_RESPONSE")
        if result.get("done_reason") == "length":
            raise ModelError("TOKEN_LIMIT")
        text = result.get("response")
        if not isinstance(text, str):
            raise ModelError("INVALID_RESPONSE")
        selected = json.loads(text)
        if not isinstance(selected, dict) or set(selected) != {"choice"}:
            raise ModelError("INVALID_CHOICE")
        choice = selected["choice"]
        if not isinstance(choice, str) or choice not in choices:
            raise ModelError("INVALID_CHOICE")
        counts = [result.get(key) for key in ("prompt_eval_count", "eval_count")]
        if any(type(n) is not int or not 0 <= n < (1 << 63) for n in counts):
            raise ModelError("INVALID_USAGE")
        prompt_count, output_count = counts
        assert isinstance(prompt_count, int) and isinstance(output_count, int)
        return choice, prompt_count, output_count
    except (ValueError, UnicodeError) as error:
        raise ModelError("INVALID_JSON") from error
