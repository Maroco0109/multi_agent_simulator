"""No Hub, Ollama or MLX access in the default test environment."""

import pytest


@pytest.fixture
def adapter(monkeypatch):
    monkeypatch.syspath_prepend("scripts")
    import llm_model

    return llm_model


class Tokenizer:
    def apply_chat_template(self, messages, *, tokenize, add_generation_prompt):
        assert not tokenize and add_generation_prompt
        assert messages[0]["role"] == "user"
        return messages[0]["content"] + ">"

    def encode(self, text, *, add_special_tokens):
        assert not add_special_tokens
        return list(map(ord, text))


def test_template_included_in_limit_and_labels_verified_in_context(adapter):
    tok = Tokenizer()
    tokens, labels = adapter.token_ids(tok, "a" * 511)
    assert len(tokens) == 512 and tokens[-1] == ord(">")
    assert labels == [48, 49, 50, 51]
    with pytest.raises(ValueError, match="template length"):
        adapter.token_ids(tok, "a" * 512)


@pytest.mark.parametrize("bad", ["merge", "split", "alias", "reordered"])
def test_invalid_boundary(adapter, bad):
    class Broken(Tokenizer):
        def encode(self, text, **kwargs):
            ids = super().encode(text, **kwargs)
            if text.endswith(">1"):
                return {
                    "merge": ids[:-2] + [99],
                    "split": ids + [0],
                    "alias": ids[:-1] + [48],
                    "reordered": ids[:-1] + [90],
                }[bad]
            return ids

    with pytest.raises(ValueError, match="continuation|unordered"):
        adapter.token_ids(Broken(), "test")


@pytest.mark.parametrize("edit", ["bytes", "missing", "extra", "link"])
def test_model_manifest_checked_before_load(adapter, tmp_path, edit):
    f = tmp_path / "config.json"
    f.write_text("{}")
    hashes = {f.name: adapter.sha256(f)}
    adapter.verify_files(tmp_path, hashes)
    if edit == "bytes":
        f.write_text("changed")
    if edit == "missing":
        f.unlink()
    if edit == "extra":
        (tmp_path / "extra.safetensors").touch()
    if edit == "link":
        f.unlink()
        f.symlink_to("missing")
    with pytest.raises(ValueError, match="model"):
        adapter.verify_files(tmp_path, hashes)
