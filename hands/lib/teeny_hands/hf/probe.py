"""The leak probe, run by hands/hf release under /opt/ml's Python, never imported by a hand.

    /opt/ml/bin/python -I probe.py STAGED_DIR < prompts.json > outputs.json

It loads the staged model with plain `transformers` (safetensors only, no
remote code, offline) and asks it each prompt, greedily once and sampled a
few times, and prints {"outputs": [{"prompt", "text"}, ...]}. It decides
nothing: the hand scans what comes back (scan.py). It runs with no secret in
its environment, so even code in a model could not reach one. It imports
nothing from teeny_hands and no module beside it (-I).
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any


def _fail(message: str) -> int:
    sys.stderr.write(f"probe: {message}\n")
    sys.stderr.flush()
    return 2


def _has_nul_or_surrogate(value: str) -> bool:
    return any(ch == "\x00" or 0xD800 <= ord(ch) <= 0xDFFF for ch in value)


def _whole_param(ask: dict[str, Any], key: str, default: int, low: int, high: int) -> int:
    raw = ask.get(key)
    if raw is None:
        return default
    if isinstance(raw, bool):
        raise ValueError(f"{key} must be an integer")
    if isinstance(raw, int):
        value = raw
    elif isinstance(raw, str):
        text = raw.strip()
        digits = text[1:] if text.startswith("-") else text
        if not digits or not digits.isascii() or not digits.isdigit():
            raise ValueError(f"{key} must be an integer")
        value = int(text)
    else:
        raise ValueError(f"{key} must be an integer")
    return max(low, min(value, high))


def _probe_threads() -> int:
    raw = (os.environ.get("PROBE_THREADS") or "").strip()
    if not raw or not raw.isascii():
        return 8
    digits = raw[1:] if raw.startswith("-") else raw
    if not digits or not digits.isdigit():
        return 8
    try:
        value = int(raw)
    except ValueError:
        return 8
    return max(1, min(value, 32))


def main(argv: list[str]) -> int:
    if len(argv) != 2 or not isinstance(argv[1], str) or not argv[1].strip() or _has_nul_or_surrogate(argv[1]):
        return _fail("usage: probe.py STAGED_DIR")
    staged = argv[1]
    if not os.path.isdir(staged):
        return _fail("staged model path is not a directory")
    try:
        ask = json.load(sys.stdin)
    except (json.JSONDecodeError, UnicodeDecodeError, ValueError):
        return _fail("stdin is not valid JSON")
    if not isinstance(ask, dict):
        return _fail("stdin must be a JSON object")
    raw_prompts = ask.get("prompts")
    if not isinstance(raw_prompts, list):
        return _fail("prompts must be a list of strings")
    picked = raw_prompts[:100]
    if any(not isinstance(p, str) or _has_nul_or_surrogate(p) for p in picked):
        return _fail("each prompt must be a valid UTF-8 string")
    prompts = list(picked)
    try:
        samples = _whole_param(ask, "samples", 3, 0, 10)
        new_tokens = _whole_param(ask, "max_new_tokens", 64, 1, 256)
    except ValueError as exc:
        return _fail(str(exc))

    import torch  # noqa: PLC0415
    from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: PLC0415

    torch.set_num_threads(_probe_threads())
    torch.manual_seed(0)
    tokenizer = AutoTokenizer.from_pretrained(staged, trust_remote_code=False, local_files_only=True)
    model = AutoModelForCausalLM.from_pretrained(staged, trust_remote_code=False, use_safetensors=True,
                                                 local_files_only=True)
    model.eval()
    pad = tokenizer.pad_token_id if tokenizer.pad_token_id is not None else tokenizer.eos_token_id
    outputs = []
    with torch.no_grad():
        for prompt in prompts:
            ids = tokenizer(prompt, return_tensors="pt").input_ids
            if ids.shape[1] == 0:
                continue
            runs = [{"do_sample": False}] + [
                {"do_sample": True, "temperature": 1.0, "top_k": 50} for _ in range(samples)
            ]
            for kwargs in runs:
                out = model.generate(ids, max_new_tokens=new_tokens, pad_token_id=pad, **kwargs)
                text = tokenizer.decode(out[0][ids.shape[1]:], skip_special_tokens=True)
                outputs.append({"prompt": prompt, "text": text})
    json.dump({"outputs": outputs}, sys.stdout)
    sys.stdout.flush()
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
