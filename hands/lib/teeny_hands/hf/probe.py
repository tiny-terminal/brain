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


def _count(ask: dict, name: str, default: int, low: int, high: int) -> int:
    value = ask.get(name, default)
    if isinstance(value, bool) or not isinstance(value, int):
        raise ValueError(f"the probe ask's {name} is not a whole number: {value!r}")
    return max(low, min(value, high))


def main(argv: list[str]) -> int:
    if len(argv) != 2:
        raise ValueError("usage: probe.py STAGED_DIR < prompts.json")
    staged = argv[1]
    ask = json.load(sys.stdin)
    if not isinstance(ask, dict):
        raise ValueError("the probe ask is not an object")
    given = ask.get("prompts")
    if not isinstance(given, list) or not all(isinstance(p, str) for p in given):
        # A prompts string would otherwise be asked letter by letter, and a
        # non-string prompt would be read as its repr: neither is the ask
        # the hand sent, so the probe refuses before any model loads.
        raise ValueError("the probe ask's prompts are not a list of strings")
    prompts = given[:100]
    samples = _count(ask, "samples", 3, 0, 10)
    new_tokens = _count(ask, "max_new_tokens", 64, 1, 256)

    import torch  # noqa: PLC0415
    from transformers import AutoModelForCausalLM, AutoTokenizer  # noqa: PLC0415

    torch.set_num_threads(max(1, min(int(os.environ.get("PROBE_THREADS", "8")), 32)))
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
            runs = [dict(do_sample=False)] + [dict(do_sample=True, temperature=1.0, top_k=50)] * samples
            for kwargs in runs:
                out = model.generate(ids, max_new_tokens=new_tokens, pad_token_id=pad, **kwargs)
                text = tokenizer.decode(out[0][ids.shape[1]:], skip_special_tokens=True)
                outputs.append({"prompt": prompt, "text": text})
    json.dump({"outputs": outputs}, sys.stdout)
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
