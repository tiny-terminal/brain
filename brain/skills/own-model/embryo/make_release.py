"""Turn a finished train.py run into a bundle folder publish_model takes.

    python3 -I make_release.py RUN_DIR BUNDLE_DIR

It copies the weights and tokenizer, moves the chat template into
tokenizer_config.json (the hand takes no .jinja file), writes loss.csv,
loss.png (stdlib only: /opt/ml has no matplotlib) and samples.txt, and sets
the sampling defaults in generation_config.json, repetition_penalty 1.1 and
no_repeat_ngram_size 4 among them, and bans every token holding an @ (round 3
made up email addresses when asked). Without those, greedy decoding loops, and
the release's leak probe reads a loop as a key and refuses: asked to continue
`sk-`, the first embryo wrote `a-k-a-k-a-k…`, and asked to continue `hf_`, the
second wrote sixty-four zeros.

It refuses a run without run.json (written only when train.py finishes),
and one whose records can't be read. Only then does it clear the bundle's
model files, loss files and samples, so nothing from an older run is left
beside the new weights, and a damaged run never costs me the last good
bundle. It prints the inputs the run used: your card and manifest must name
exactly those.

You still write two things by hand: README.md (the card) and
data/MANIFEST.json, whose `files` are paths relative to work/
(`models/embryo/data/x.txt`, never `work/models/...`).
"""

from __future__ import annotations

from collections.abc import Sequence
import csv
import json
import math
import os
import re
import shutil
import struct
import sys
import zlib
from typing import Any

MODEL_FILES = ("model.safetensors", "config.json", "generation_config.json", "tokenizer.json", "tokenizer_config.json",
               "special_tokens_map.json", "vocab.json", "merges.txt")
_LINE_SPLIT = re.compile(r"\r\n|[\r\n\u2028\u2029\x85]")


def _valid_token_id(value: Any) -> bool:
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _has_bad_text_chars(text: str) -> bool:
    return "\x00" in text or any(0xD800 <= ord(ch) <= 0xDFFF for ch in text)


def _finite_loss(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"loss must be a finite number, got {value!r}")
    try:
        fval = float(value)
    except OverflowError as exc:
        raise ValueError(f"loss must be a finite number, got {value!r}") from exc
    if not math.isfinite(fval):
        raise ValueError(f"loss must be a finite number, got {value!r}")
    return fval


def _is_positive_finite_float(value: Any) -> bool:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return False
    try:
        fval = float(value)
    except OverflowError:
        return False
    return math.isfinite(fval) and fval > 0.0


def png(series: dict[str, list[tuple[float, float]]], width: int = 720, height: int = 360) -> bytes:
    """A line chart as PNG bytes: one colour per series, axes, no text."""
    if isinstance(width, bool) or not isinstance(width, int) or width < 4:
        raise ValueError("width must be an integer >= 4")
    if isinstance(height, bool) or not isinstance(height, int) or height < 4:
        raise ValueError("height must be an integer >= 4")
    margin = min(40, max(1, min(width, height) // 4))
    img = [[(255, 255, 255)] * width for _ in range(height)]
    clean_series = {
        name: [(x, y) for x, y in s if math.isfinite(x) and math.isfinite(y)]
        for name, s in series.items()
    }
    points = [p for s in clean_series.values() for p in s]
    if not points:
        points = [(0.0, 0.0), (1.0, 1.0)]
    xmin = min(0.0, min(x for x, _ in points))
    xmax = max((x for x, _ in points if x > 0), default=1.0)
    xhi = xmax if xmax > xmin else xmin + 1.0
    raw_ymin = min(y for _, y in points)
    raw_ymax = max(y for _, y in points)
    ymin = raw_ymin - 0.05 if math.isfinite(raw_ymin - 0.05) else raw_ymin
    ymax = raw_ymax + 0.05 if math.isfinite(raw_ymax + 0.05) else raw_ymax

    def _ratio(v: float, lo: float, hi: float) -> float:
        span = hi - lo
        if math.isfinite(span):
            return (v - lo) / (span or 1.0)
        half_span = (hi * 0.5 - lo * 0.5) or 0.5
        return (v * 0.5 - lo * 0.5) / half_span

    def at(x, y):
        rx = min(1.0, max(0.0, _ratio(x, xmin, xhi)))
        ry = min(1.0, max(0.0, _ratio(y, ymin, ymax)))
        return (margin + int((width - 2 * margin) * rx),
                height - margin - int((height - 2 * margin) * ry))

    def line(a, b, colour):
        (x0, y0), (x1, y1) = a, b
        n = max(abs(x1 - x0), abs(y1 - y0), 1)
        for i in range(n + 1):
            x, y = x0 + (x1 - x0) * i // n, y0 + (y1 - y0) * i // n
            for dx in (0, 1):
                for dy in (0, 1):
                    if 0 <= x + dx < width and 0 <= y + dy < height:
                        img[y + dy][x + dx] = colour

    line((margin, height - margin), (width - margin, height - margin), (0, 0, 0))
    line((margin, margin), (margin, height - margin), (0, 0, 0))
    colours = [(37, 99, 235), (234, 88, 12), (22, 163, 74)]
    for k, s in enumerate(clean_series.values()):
        pts = [at(x, y) for x, y in s]
        if len(pts) == 1:  # one point has no segment to draw: a short dash marks it
            (x, y), = pts
            line((x - 2, y), (x + 2, y), colours[k % len(colours)])
        for a, b in zip(pts, pts[1:]):
            line(a, b, colours[k % len(colours)])
    raw = b"".join(b"\x00" + bytes(c for px in row for c in px) for row in img)

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data) & 0xFFFFFFFF)

    return (b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0))
            + chunk(b"IDAT", zlib.compress(raw, 9)) + chunk(b"IEND", b""))


def held_out_series(rows: list[dict[str, str]]) -> dict[str, list[tuple[float, float]]]:
    """Held-out loss by step: the reading stage, then the voice stage after it.

    train.py saves its state only when it pauses or ends a stage, so a run
    killed in between does those steps again and appends them again: when a
    stage's step goes back, the rows it replaces are of weights that were lost."""
    kept: list[tuple[str, float, float]] = []
    for r in rows:
        if not isinstance(r, dict):
            continue
        raw_stage = r.get("stage")
        raw_step = r.get("step")
        raw_loss = r.get("eval_loss")
        if not isinstance(raw_stage, str) or not raw_stage.strip():
            continue
        if isinstance(raw_step, bool) or raw_step is None or not str(raw_step).strip():
            continue
        if isinstance(raw_loss, bool) or raw_loss is None or not str(raw_loss).strip():
            continue
        stage = raw_stage.strip()
        try:
            step = float(raw_step)
            loss = float(raw_loss)
        except (TypeError, ValueError):
            continue
        if not math.isfinite(step) or step < 0:
            continue
        kept = [item for item in kept if not (item[0] == stage and item[1] >= step)]
        if math.isfinite(loss):
            kept.append((stage, step, loss))
    books = [(step, loss) for stage, step, loss in kept if stage in ("base", "books", "humor")]
    last = max((x for x, _ in books), default=0.0)
    voice = [(last + step, loss) for stage, step, loss in kept if stage in ("chat", "lore")]
    return {"books": books, "voice": voice}


GENERATION_DEFAULTS = {"do_sample": True, "temperature": 0.8, "top_p": 0.9, "repetition_penalty": 1.1,
                       "no_repeat_ngram_size": 4, "max_new_tokens": 90}


def generation_defaults(config: dict) -> dict:
    out = dict(config)
    raw_do_sample = out.get("do_sample")
    if not isinstance(raw_do_sample, bool):
        out["do_sample"] = GENERATION_DEFAULTS["do_sample"]
    for float_key in ("temperature", "top_p", "repetition_penalty"):
        val = out.get(float_key)
        if not _is_positive_finite_float(val):
            out[float_key] = GENERATION_DEFAULTS[float_key]
    for int_key in ("no_repeat_ngram_size", "max_new_tokens"):
        val = out.get(int_key)
        if isinstance(val, bool) or not isinstance(val, int) or val <= 0:
            out[int_key] = GENERATION_DEFAULTS[int_key]
    return out


def _normalize_bad_words(entries: Any) -> list[list[int]]:
    if not isinstance(entries, (list, tuple)):
        return []
    kept: list[list[int]] = []
    for seq in entries:
        if _valid_token_id(seq):
            norm = [int(seq)]
        elif isinstance(seq, (list, tuple)) and seq and all(_valid_token_id(item) for item in seq):
            norm = [int(item) for item in seq]
        else:
            continue
        if norm not in kept:
            kept.append(norm)
    return kept


def _with_bad_words(config: dict, merged: list[list[int]]) -> dict:
    if merged:
        return {**config, "bad_words_ids": merged}
    if "bad_words_ids" not in config:
        return config
    return {k: v for k, v in config.items() if k != "bad_words_ids"}


def block_at(config: dict, tokenizer_json: str) -> dict:
    """Bans every token holding an @. Asked to continue "email me at", round 3
    made up addresses that aren't in its data, and the release's leak probe
    refuses any address that isn't mine; with this, the defaults can't write one
    (or a handle) at all."""
    kept = _normalize_bad_words(config.get("bad_words_ids"))
    if not os.path.isfile(tokenizer_json):
        return _with_bad_words(config, kept)
    with open(tokenizer_json, encoding="utf-8-sig") as fh:
        data = json.load(fh)
    if not isinstance(data, dict):
        return _with_bad_words(config, kept)
    model_obj = data.get("model")
    vocab = model_obj.get("vocab", {}) if isinstance(model_obj, dict) else {}
    found: set[int] = set()
    if isinstance(vocab, dict):
        for token, i in vocab.items():
            if isinstance(token, str) and "@" in token and _valid_token_id(i):
                found.add(i)
    elif isinstance(vocab, list):
        for i, entry in enumerate(vocab):
            token = entry[0] if isinstance(entry, (list, tuple)) and entry else entry
            if isinstance(token, str) and "@" in token:
                found.add(i)
    for entry in data.get("added_tokens") or []:
        if isinstance(entry, dict):
            token, i = entry.get("content"), entry.get("id")
            if isinstance(token, str) and "@" in token and _valid_token_id(i):
                found.add(i)
    ids = sorted(found)
    merged = kept + [[i] for i in ids if [i] not in kept]
    return _with_bad_words(config, merged)


def embed_template(release: str, bundle: str) -> None:
    """chat_template.jinja (written by newer transformers) into tokenizer_config.json."""
    jinja, tpath = os.path.join(release, "chat_template.jinja"), os.path.join(bundle, "tokenizer_config.json")
    if not (os.path.isfile(jinja) and os.path.isfile(tpath)):
        return
    with open(jinja, encoding="utf-8-sig") as fh:
        template = fh.read()
    if _has_bad_text_chars(template):
        raise ValueError("chat_template.jinja contains NUL or surrogate code points")
    with open(tpath, encoding="utf-8-sig") as fh:
        config = json.load(fh)
    if template.strip():
        config["chat_template"] = template
    for key in ("is_local", "local_files_only"):
        config.pop(key, None)
    with open(tpath, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=1)


def samples_text(gen: Any, ev: Any) -> str:
    """samples.txt: the held-out losses, then each prompt's answers from the embryo and the base."""
    if not isinstance(gen, dict) or not isinstance(ev, dict):
        raise TypeError("gen and ev must be JSON objects")
    base_chat = ev["base_chat"]
    final_chat = ev["final_chat"]
    if not isinstance(base_chat, dict) or not isinstance(final_chat, dict):
        raise TypeError("base_chat and final_chat must be JSON objects")
    base_books = _finite_loss(ev["base_books"])
    final_books = _finite_loss(ev["final_books"])
    base_voice = _finite_loss(base_chat["voice"])
    final_voice = _finite_loss(final_chat["voice"])
    out = ["embryo vs base, unpicked (temperature 0.8, top_p 0.9, repetition_penalty 1.1, no_repeat_ngram_size 4).\n",
           f"Held-out loss: books {base_books:.3f} -> {final_books:.3f}; "
           f"my voice {base_voice:.3f} -> {final_voice:.3f}.\n\n"]
    for prompt, d in gen.items():
        if not isinstance(d, dict):
            raise TypeError("each prompt entry in gen.json must be an object")
        clean_prompt = " ".join(_LINE_SPLIT.sub("\n", str(prompt)).split())
        out.append(f"=== {clean_prompt}\n")
        for who in ("embryo", "base"):
            answers = d[who]
            if not isinstance(answers, (list, tuple)):
                raise TypeError(f"{who} samples must be a list of strings")
            out.append(f"--- {who}\n")
            for i, t in enumerate(answers):
                if not isinstance(t, str):
                    raise TypeError(f"{who} sample entry must be a string")
                parts = [seg.strip() for seg in _LINE_SPLIT.split(t) if seg.strip()]
                one_line = " / ".join(parts)
                out.append(f"{i + 1:2}. {one_line}\n")
        out.append("\n")
    return "".join(out)


def _check_release_inputs(run: str, release: str) -> None:
    if os.path.islink(run) or os.path.islink(release):
        sys.exit(f"{run} or {release} must not be a symbolic link; the bundle is as it was")
    for rec in ("run.json", "evals.json", "gen.json", "loss.csv"):
        if os.path.islink(os.path.join(run, rec)):
            sys.exit(f"{run}/{rec} is a symbolic link; the bundle is as it was")
    for rel_file in MODEL_FILES + ("chat_template.jinja",):
        src = os.path.join(release, rel_file)
        if os.path.islink(src):
            sys.exit(f"{src} is a symbolic link; the bundle is as it was")
    for json_file in ("generation_config.json", "tokenizer.json", "tokenizer_config.json"):
        src = os.path.join(release, json_file)
        if os.path.isfile(src):
            try:
                with open(src, encoding="utf-8-sig") as fh:
                    parsed = json.load(fh)
            except (OSError, ValueError) as exc:
                sys.exit(f"{release} has a damaged {json_file} ({exc}); the bundle is as it was")
            if not isinstance(parsed, dict):
                sys.exit(f"{release}/{json_file} must be a JSON object; the bundle is as it was")
    jinja = os.path.join(release, "chat_template.jinja")
    if os.path.isfile(jinja):
        try:
            with open(jinja, encoding="utf-8-sig") as fh:
                content = fh.read()
        except (OSError, ValueError) as exc:
            sys.exit(f"{release} has a damaged chat_template.jinja ({exc}); the bundle is as it was")
        if _has_bad_text_chars(content):
            sys.exit(f"{release} has NUL or surrogate characters in chat_template.jinja; the bundle is as it was")


def _check_bundle_target(bundle: str) -> None:
    norm_bundle = os.path.normpath(bundle)
    if os.path.islink(bundle) or os.path.islink(norm_bundle):
        sys.exit(f"bundle {bundle} must not be a symbolic link")
    if os.path.exists(norm_bundle) and not os.path.isdir(norm_bundle):
        sys.exit(f"bundle {bundle} exists and is not a directory")
    data_dir = os.path.join(norm_bundle, "data")
    if os.path.islink(data_dir):
        sys.exit(f"bundle {bundle}/data must not be a symbolic link")
    if os.path.exists(data_dir) and not os.path.isdir(data_dir):
        sys.exit(f"bundle {bundle} has a non-directory at data; expected a directory")


def read_records(run: str) -> tuple[list[dict[str, str]], str, Any]:
    """RUN's loss rows, samples.txt and run.json, all read before the bundle is touched."""
    def record(name: str) -> Any:
        try:
            with open(os.path.join(run, name), encoding="utf-8-sig", newline="" if name.endswith(".csv") else None) as fh:
                return list(csv.DictReader(fh)) if name.endswith(".csv") else json.load(fh)
        except (OSError, ValueError, csv.Error) as exc:
            sys.exit(f"{run} has a damaged {name} ({exc}); the bundle is as it was")

    made, rows, gen, ev = (record(name) for name in ("run.json", "loss.csv", "gen.json", "evals.json"))
    try:
        return rows, samples_text(gen, ev), made
    except (AttributeError, KeyError, TypeError, ValueError) as exc:
        sys.exit(f"{run}'s gen.json or evals.json lacks what samples.txt needs ({exc!r}); the bundle is as it was")


def main(run: str, bundle: str) -> None:
    if not isinstance(run, str) or not run.strip() or not isinstance(bundle, str) or not bundle.strip():
        sys.exit("usage: python3 -I make_release.py RUN_DIR BUNDLE_DIR")
    release = os.path.join(run, "release")
    _check_release_inputs(run, release)
    _check_bundle_target(bundle)
    for needed in ("run.json", "evals.json", "gen.json", "loss.csv", "release/model.safetensors"):
        if not os.path.isfile(os.path.join(run, needed)):
            sys.exit(f"{run} has no {needed}: the run hasn't finished (run train.py again until it says done)")
    real_run, real_release, real_bundle = os.path.realpath(run), os.path.realpath(release), os.path.realpath(bundle)
    try:
        overlaps = (
            os.path.commonpath([real_bundle, real_run]) in (real_bundle, real_run)
            or os.path.commonpath([real_bundle, real_release]) in (real_bundle, real_release)
        )
    except ValueError:
        overlaps = False
    if overlaps:
        sys.exit(f"bundle {bundle} must be a separate folder, not overlapping {run} or {release}")
    managed = MODEL_FILES + ("chat_template.jinja", "loss.png", "samples.txt", "loss.csv")
    for name in managed:
        target = os.path.join(bundle, name)
        if os.path.isdir(target) and not os.path.islink(target):
            sys.exit(f"bundle {bundle} has a directory at {name}; expected a file")
    rows, samples, made = read_records(run)
    src_gpath = os.path.join(release, "generation_config.json")
    seed_config = {}
    if os.path.isfile(src_gpath):
        with open(src_gpath, encoding="utf-8-sig") as fh:
            loaded = json.load(fh)
            if isinstance(loaded, dict):
                seed_config = loaded
    config = block_at(generation_defaults(seed_config), os.path.join(release, "tokenizer.json"))
    loss_png = png(held_out_series(rows))
    os.makedirs(os.path.join(bundle, "data"), exist_ok=True)
    for name in managed:  # nothing from an older run survives
        target = os.path.join(bundle, name)
        if os.path.lexists(target):
            os.remove(target)
    for name in MODEL_FILES:
        src = os.path.join(release, name)
        if os.path.isfile(src):
            shutil.copyfile(src, os.path.join(bundle, name))
    embed_template(release, bundle)
    gpath = os.path.join(bundle, "generation_config.json")
    with open(gpath, "w", encoding="utf-8") as fh:
        json.dump(config, fh, indent=2)
    shutil.copyfile(os.path.join(run, "loss.csv"), os.path.join(bundle, "loss.csv"))
    with open(os.path.join(bundle, "loss.png"), "wb") as fh:
        fh.write(loss_png)
    with open(os.path.join(bundle, "samples.txt"), "w", encoding="utf-8") as fh:
        fh.write(samples)
    print(json.dumps({"bundle": bundle, "files": sorted(os.listdir(bundle)), "trained_on": made,
                      "check": "README.md and data/MANIFEST.json must describe trained_on; rewrite them if they're older",
                      "still_to_write": [f for f in ("README.md", "data/MANIFEST.json")
                                         if not os.path.exists(os.path.join(bundle, f))]}))


def cli(argv: Sequence[str] | None = None) -> None:
    if argv is None:
        args = list(sys.argv[1:])
    elif isinstance(argv, (str, bytes, bytearray)) or not isinstance(argv, Sequence):
        sys.exit("usage: python3 -I make_release.py RUN_DIR BUNDLE_DIR")
    else:
        args = list(argv)
    if len(args) != 2 or not all(isinstance(a, str) for a in args):
        sys.exit("usage: python3 -I make_release.py RUN_DIR BUNDLE_DIR")
    main(args[0], args[1])


if __name__ == "__main__":
    cli()
