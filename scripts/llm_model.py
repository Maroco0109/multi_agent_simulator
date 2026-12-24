"""LLM-03: pinned local Qwen files, chat boundary checks and frozen MLX inference."""

import argparse
import hashlib
import json
import os
import subprocess
from importlib.metadata import version

from cooperation_pilot import ROOT
from llm_splits import BASE

from mas_sandbox.policies.llm_prompt import GOALS, TOKEN_LIMIT

CACHE_LIMIT = 128 * 2**20
CONFIG = ROOT / "configs/llm06"
MANIFEST = json.loads((CONFIG / "qwen.json").read_text())
MODEL = BASE / MANIFEST["revision"]


def sha256(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def verify_files(folder, hashes):
    if folder.resolve() != folder.absolute() or {p.name for p in folder.iterdir()} != set(hashes):
        raise ValueError("unexpected model folder contents")
    for name, expected in hashes.items():
        path = folder / name
        if path.is_symlink() or not path.is_file() or sha256(path) != expected:
            raise ValueError(f"model file mismatch: {name}")


def download():
    """Fetch only the listed public assets. Never pass user credentials to the Hub."""
    if MODEL.resolve() != MODEL.absolute():
        raise ValueError("linked model path")
    MODEL.mkdir(mode=0o700, parents=True, exist_ok=True)
    for name, expected in MANIFEST["sha256"].items():
        dest = MODEL / name
        if dest.exists():
            continue
        url = f"https://huggingface.co/{MANIFEST['repo']}/resolve/{MANIFEST['revision']}/{name}"
        partial = MODEL / (name + ".part")
        with partial.open("xb") as stream:
            subprocess.run(
                ["curl", "-q", "-fsSL", "--proto", "=https", "--max-time", "1500", url],
                stdout=stream,
                check=True,
            )
        if sha256(partial) != expected:
            raise ValueError(f"download mismatch: {name}")
        partial.rename(dest)


def versions():
    packages = {}
    for line in (CONFIG / "requirements.txt").read_text().splitlines():
        if "==" in line:
            name, expected = line.split()[0].split("==")
            if version(name) != expected:
                raise RuntimeError(f"environment mismatch: {name}")
            packages[name] = expected
    return packages


def render(tokenizer, text):
    return tokenizer.apply_chat_template(
        [{"role": "user", "content": text}], tokenize=False, add_generation_prompt=True
    )


def encode(tokenizer, text):
    return tokenizer.encode(text, add_special_tokens=False)


def token_ids(tokenizer, text):
    """Check each candidate at the real assistant boundary, including prefix merges."""
    prefix = render(tokenizer, text)
    tokens = encode(tokenizer, prefix)
    if not 0 < len(tokens) <= TOKEN_LIMIT:
        raise ValueError("invalid template length")
    ids = []
    for label in GOALS:
        full = encode(tokenizer, prefix + str(label))
        if len(full) != len(tokens) + 1 or full[:-1] != tokens:
            raise ValueError("label is not one continuation token")
        ids.append(full[-1])
    # The reference scorer breaks exact ties by label. Require the same token-ID order.
    if sorted(set(ids)) != ids:
        raise ValueError("duplicate or unordered action IDs")
    return tokens, ids


class FrozenModel:
    def __init__(self):
        os.environ.update(HF_HUB_OFFLINE="1", HF_HUB_DISABLE_TELEMETRY="1")
        import mlx.core as mx
        from mlx.utils import tree_flatten
        from mlx_lm import load

        self.mx = mx
        mx.set_cache_limit(CACHE_LIMIT)
        self.model, self.tokenizer = load(
            str(MODEL), tokenizer_config={"local_files_only": True}, trust_remote_code=False
        )
        self.model.eval()
        self.model.freeze()
        if tree_flatten(self.model.trainable_parameters()):
            raise ValueError("base model is not frozen")
        self.ids = token_ids(self.tokenizer, "Goal:")[1]

    def count_tokens(self, text):
        return len(encode(self.tokenizer, render(self.tokenizer, text)))

    def infer(self, text):
        tokens, ids = token_ids(self.tokenizer, text)
        if ids != self.ids:
            raise ValueError("context-dependent action IDs")
        mx = self.mx
        logits = self.model(mx.array(tokens)[None])[0, -1, mx.array(ids)].astype(mx.float32)
        return tokens, logits.tolist()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--download", action="store_true")
    if parser.parse_args().download:
        download()
    verify_files(MODEL, MANIFEST["sha256"])
    print("Verified", MANIFEST["repo"], MANIFEST["revision"])
