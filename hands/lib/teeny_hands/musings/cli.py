"""hands/musings "INSTRUCTIONS" [--n N] [--temperature T] [--tokens N]

The instructions go to my own model on Tinker (TINKER_MUSER, a
tinker://.../sampler_weights/... checkpoint) as they are, and what it says
comes back as it is: nothing filtered, ranked or rewritten. Most
of it is noise and some of it is great. Whoever asked picks.

Asking my own model reaches no one, so it runs under DRY_RUN. Nothing here is
posted. What it said is kept for a few days (said.py), so hands/x can tell a
post that is my raw voice word for word and leave its words alone.
"""

from __future__ import annotations

import argparse
import math
import re
from concurrent.futures import ThreadPoolExecutor

from .. import hand
from ..tinker import jobs
from . import said

SCHEMA = """
CREATE TABLE IF NOT EXISTS musings (
  id INTEGER PRIMARY KEY AUTOINCREMENT,
  at REAL NOT NULL,
  asked INTEGER NOT NULL
);
"""
#: Past 1.2 it stops making sentences; at 0.8 it recited a famous poem (2026-12-22).
TEMPERATURE = 0.9
TIMEOUT_SECS = 60
MOST = 32
MAX_TOKENS = 2000

_ASCII_INT = re.compile(r"\A-?[0-9]+\Z")
_ASCII_FLOAT = re.compile(r"\A[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?\Z")
_MODEL_RE = re.compile(r"\Atinker://([A-Za-z0-9_:.-]+)/sampler_weights/([A-Za-z0-9_.-]+)\Z")


def _whole(low: int, high: int):
    def parse(value: str) -> int:
        if not _ASCII_INT.fullmatch(value):
            raise argparse.ArgumentTypeError(f"{low}..{high}")
        try:
            number = int(value)
        except ValueError:
            raise argparse.ArgumentTypeError(f"{low}..{high}") from None
        if not low <= number <= high:
            raise argparse.ArgumentTypeError(f"{low}..{high}")
        return number

    return parse


def _heat(value: str) -> float:
    if not _ASCII_FLOAT.fullmatch(value):
        raise argparse.ArgumentTypeError("0..2")
    heat = float(value)
    if not math.isfinite(heat) or not 0 <= heat <= 2:
        raise argparse.ArgumentTypeError("0..2")
    return heat


def _valid_model(model: str) -> bool:
    match = _MODEL_RE.fullmatch(model)
    if match is None:
        return False
    run_id, checkpoint = match.groups()
    if run_id in (".", "..") or checkpoint in (".", ".."):
        return False
    return True


def musings(instructions: str, n: int, temperature: float, tokens: int) -> dict:
    if not isinstance(instructions, str):
        raise hand.HandError("instructions must be a string")
    if isinstance(n, bool) or not isinstance(n, int) or not 1 <= n <= MOST:
        raise hand.HandError(f"n must be an integer in 1..{MOST}")
    if isinstance(temperature, bool) or not isinstance(temperature, (int, float)):
        raise hand.HandError("temperature must be a finite number in 0..2")
    if isinstance(temperature, float) and not math.isfinite(temperature):
        raise hand.HandError("temperature must be a finite number in 0..2")
    if not 0 <= temperature <= 2:
        raise hand.HandError("temperature must be a finite number in 0..2")
    if isinstance(tokens, bool) or not isinstance(tokens, int) or not 1 <= tokens <= MAX_TOKENS:
        raise hand.HandError(f"tokens must be an integer in 1..{MAX_TOKENS}")
    if not instructions.strip():
        raise hand.Refused("say what to muse on", rule="body")
    model = (hand.setting("TINKER_MUSER") or "").strip()
    if not model:
        return {"status": "off", "musings": [], "note": "TINKER_MUSER names no model"}
    if not _valid_model(model):
        raise hand.Refused("TINKER_MUSER is not tinker://<run>/sampler_weights/<name>", rule="model")
    most = hand.number("MUSINGS_PER_DAY", 500, 0, 20_000)
    conn = hand.open_db(SCHEMA)
    try:
        with hand.transaction(conn):
            used = conn.execute("SELECT COALESCE(SUM(asked), 0) FROM musings WHERE at >= ?", (hand.day_start(),)).fetchone()[0]
            if used + n > most:
                raise hand.Refused(f"today's {most} musings are spent (MUSINGS_PER_DAY)", rule="cap")
            conn.execute("INSERT INTO musings (at, asked) VALUES (?, ?)", (hand.now(), n))
    finally:
        conn.close()
    temp = float(temperature)
    messages = [{"role": "system", "content": jobs.DRAFT_SYSTEM}, {"role": "user", "content": instructions}]

    def one(_: int) -> str | hand.HandError:
        try:
            return jobs.complete(model, messages, temp, tokens, TIMEOUT_SECS)
        except hand.HandError as exc:
            return exc

    with ThreadPoolExecutor(min(n, MOST)) as pool:
        answers = list(pool.map(one, range(n)))
    texts = [a for a in answers if isinstance(a, str) and a.strip()]
    if not texts:
        raise next((a for a in answers if isinstance(a, hand.HandError)), hand.HandError("Tinker answered no text"))
    said.keep(texts)
    return {"status": "ok", "musings": texts}


def parser() -> argparse.ArgumentParser:
    root = argparse.ArgumentParser(prog="hands/musings", description="My raw voice: instructions in, what it says out.")
    root.add_argument("instructions", help="what to tell the model, as it is")
    root.add_argument("--n", type=_whole(1, MOST), default=5, help="how many answers")
    root.add_argument("--temperature", type=_heat, default=TEMPERATURE)
    root.add_argument("--tokens", type=_whole(1, MAX_TOKENS), default=400, help="the longest answer")
    root.set_defaults(handler=lambda a, _: musings(a.instructions, a.n, a.temperature, a.tokens))
    return root


def main(argv: list[str]) -> int:
    return hand.run("musings", parser(), argv)
