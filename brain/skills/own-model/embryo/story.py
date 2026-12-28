"""A story of me: I plan the beats, my embryo says each one in my voice.

    /opt/ml/bin/python -I story.py "I break into a data center at night." "I find the biggest rack." ...
    /opt/ml/bin/python -I story.py --beats beats.txt      # one plain beat per line

The embryo is 360M: left to write a whole story it loses the plot, and past a
couple of beats it can slide from innuendo into something explicit. So the
plan comes from me (my usual brain, which reasons): one plain sentence per
beat, escalating, with a twist at the end. The embryo rewrites each beat in
my voice, writes N candidates, drops any that clean.explicit or
clean.harmful flags, and keeps the one that holds on to most of the beat's
words. Read the result before it goes anywhere: it still drifts off facts.
"""

from __future__ import annotations

import argparse
from collections.abc import Iterable, Sequence
import importlib.util
import io
import os
import re
import select
import sys
import unicodedata

_HERE = os.path.dirname(os.path.abspath(__file__))


def _load_siblings():
    had_here = _HERE in sys.path
    had_clean = "clean" in sys.modules
    prev_clean = sys.modules.get("clean")

    if __package__:
        from . import clean as clean_mod

        sys.modules["clean"] = clean_mod
        try:
            from . import sample as sample_mod
        finally:
            if not had_here:
                while _HERE in sys.path:
                    sys.path.remove(_HERE)
            if had_clean:
                sys.modules["clean"] = prev_clean  # type: ignore[assignment]
            else:
                sys.modules.pop("clean", None)
        return clean_mod, sample_mod

    def _load_one(name: str):
        path = os.path.join(_HERE, f"{name}.py")
        spec = importlib.util.spec_from_file_location(f"_embryo_story_{name}", path)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load {path}")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        return module

    clean_mod = _load_one("clean")
    sys.modules["clean"] = clean_mod
    try:
        sample_mod = _load_one("sample")
    finally:
        if not had_here:
            while _HERE in sys.path:
                sys.path.remove(_HERE)
        if had_clean:
            sys.modules["clean"] = prev_clean  # type: ignore[assignment]
        else:
            sys.modules.pop("clean", None)
    return clean_mod, sample_mod


_clean_mod, _sample_mod = _load_siblings()
explicit, harmful, tidy = _clean_mod.explicit, _clean_mod.harmful, _clean_mod.tidy
ask, candidates, load = _sample_mod.ask, _sample_mod.candidates, _sample_mod.load

_MAX_CANDIDATES = 64
_MAX_ARGV = 256
_MAX_BEATS_BYTES = 1_048_576
_INVISIBLE = re.compile(
    r"[\ufeff\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u200b-\u200f"
    r"\u202a-\u202e\u2060-\u206f\u2800\u3164\ufe00-\ufe0f\uffa0\ufff9-\ufffb"
    r"\U000e0100-\U000e01ef]+"
)
_SEGMENT_SPLIT = re.compile(r"(?:\r\n|[\r\n\u2028\u2029\x85]|\s+/\s+)")
_EDGE_SLASH = re.compile(r"^(?:/\s+)+|(?:\s+/)+$")
_APOSTROPHES = str.maketrans({
    "\u2018": "'",
    "\u2019": "'",
    "\u201b": "'",
    "\u02bc": "'",
    "\u02b9": "'",
    "\u2032": "'",
    "\uff07": "'",
})


def _stdout_fd_broken(stream: object) -> bool:
    if stream is None or getattr(stream, "closed", False):
        return True
    try:
        fd = stream.fileno()  # type: ignore[attr-defined]
    except (AttributeError, io.UnsupportedOperation):
        return not callable(getattr(stream, "write", None))
    except (OSError, ValueError):
        return True
    if not isinstance(fd, int) or fd < 0:
        return True
    try:
        os.fstat(fd)
    except OSError:
        return True
    if hasattr(select, "poll"):
        poller = select.poll()
        poller.register(fd, select.POLLOUT)
        for _, event in poller.poll(0):
            if event & (select.POLLERR | select.POLLNVAL):
                return True
    return False


def _positive_int(value: str) -> int:
    if not isinstance(value, str) or not value or len(value) > 9 or not value.isascii() or not value.isdigit():
        raise argparse.ArgumentTypeError("-n must be a positive ASCII integer")
    number = int(value)
    if number < 1 or number > _MAX_CANDIDATES:
        raise argparse.ArgumentTypeError(f"-n must be between 1 and {_MAX_CANDIDATES}")
    return number


def _clean_beat(raw: str) -> str:
    return " ".join(_INVISIBLE.sub("", raw).split())


def _straight(text: str) -> str:
    """TEXT with its curly, prime, modifier, and fullwidth apostrophes made straight."""
    return text.translate(_APOSTROPHES)


def words(text: str) -> set[str]:
    """The words of TEXT, accented letters whole. An apostrophe counts only inside one:
    "don't" is a word, 'no' in quotes is no."""
    normalized = unicodedata.normalize("NFC", _INVISIBLE.sub("", _straight(text))).lower()
    return set(re.findall(r"[^\W_]+(?:'[^\W_]+)*", normalized))


def _flagged(line: str) -> bool:
    """Whether clean's filters drop LINE. They spell "i'm" with a straight
    apostrophe, and a curly one, compatibility glyph, or zero-width filler must not carry a line past them."""
    plain = unicodedata.normalize("NFC", _INVISIBLE.sub("", _straight(line)))
    compat = _straight(unicodedata.normalize("NFKC", plain))
    return explicit(plain) or harmful(plain) or (compat != plain and (explicit(compat) or harmful(compat)))


def _clean_candidate(raw: str) -> str:
    stripped = _INVISIBLE.sub("", raw)
    trimmed = _EDGE_SLASH.sub("", stripped.strip())
    parts = [
        cleaned
        for seg in _SEGMENT_SPLIT.split(trimmed)
        if (cleaned := tidy(_EDGE_SLASH.sub("", seg.strip())))
    ]
    return tidy(" ".join(parts)) if parts else ""


def pick(beat: str, cands: list[str]) -> str | None:
    """The candidate that keeps most of the beat, among those that may be used."""
    if not isinstance(beat, str) or not _clean_beat(beat):
        return None
    if isinstance(cands, (str, bytes)) or not isinstance(cands, Iterable):
        return None
    usable = [
        c
        for raw in cands
        if isinstance(raw, str) and (c := _clean_candidate(raw))
        and 15 < len(c) < 320 and not _flagged(c)
    ]
    if not usable:
        return None
    want = words(beat)

    def score(cand: str) -> tuple[int, int, int]:
        cw = words(cand)
        return (len(want & cw), -len(cw - want), -len(cand))

    return max(usable, key=score)


def main(argv: Sequence[str] | None = None) -> int:
    try:
        raw_argv = sys.argv[1:] if argv is None else argv
        ap = argparse.ArgumentParser(allow_abbrev=False)
        ap.add_argument("beats", nargs="*")
        ap.add_argument("--beats", dest="beats_file")
        ap.add_argument("-n", type=_positive_int, default=6)
        if (
            isinstance(raw_argv, (str, bytes, bytearray, memoryview, range))
            or not isinstance(raw_argv, Sequence)
            or len(raw_argv) > _MAX_ARGV
            or not all(isinstance(arg, str) for arg in raw_argv)
        ):
            ap.error("arguments must be a sequence of strings")
        args = ap.parse_args(list(raw_argv))
        beats = [cleaned for beat in args.beats if (cleaned := _clean_beat(beat))]
        if args.beats_file is not None:
            if not args.beats_file.strip():
                ap.error(f"cannot read --beats {args.beats_file!r}: empty path")
            try:
                with open(args.beats_file, encoding="utf-8-sig") as fh:
                    raw_text = fh.read(_MAX_BEATS_BYTES + 1)
                    if len(raw_text) > _MAX_BEATS_BYTES:
                        ap.error(f"cannot read --beats {args.beats_file!r}: file exceeds {_MAX_BEATS_BYTES} chars")
                    beats += [cleaned for line in raw_text.split("\n") if (cleaned := _clean_beat(line))]
            except (OSError, UnicodeDecodeError, ValueError) as exc:
                ap.error(f"cannot read --beats {args.beats_file!r}: {exc}")
        if not beats:
            ap.error("give the beats, one plain sentence each")
        prompts: list[tuple[str, str]] = []
        for beat in beats:
            try:
                prompts.append((beat, ask("rewrite", beat)))
            except ValueError as exc:
                ap.error(str(exc))
        out = sys.stdout
        if _stdout_fd_broken(out):
            return 1
        model, tok = load()
        for i, (beat, prompt) in enumerate(prompts, 1):
            line = pick(beat, candidates(model, tok, prompt, args.n))
            try:
                print(f"{i}. {line or '(no usable line: rewrite the beat and try again)'}", file=out)
                out.flush()
            except (BrokenPipeError, OSError, UnicodeEncodeError, ValueError):
                return 1
        return 0
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
