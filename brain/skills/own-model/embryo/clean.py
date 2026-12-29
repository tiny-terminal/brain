"""The pure pieces of my embryo scripts, kept free of torch so a test can import them.

- `keep(text)`: whether a post of mine may train a model (no handle, address,
  price or dated prediction ever goes into weights).
- `setup(text)`: a prompt as the model should see it. A trailing space makes
  the next token one that starts without a space, which in SmolLM2's
  tokenizer is mostly digits: "gm. " came back as citation numbers.
- `first_line`, `first_sentence`, `sentences`: cutting a sample down.
- `lr_at`: warmup, then cosine to a tenth of the peak.
- `SYSTEM`, `with_system(template)`: the embryo is a chat model; its template's
  default system line becomes "you are teeny.", so a caller who sends no system
  message still gets me.
- `CHAT_PROMPTS`: what every run is sampled on, one per thing it was taught.
- `tidy(text)`: a training answer without the chatbot tics the cleaning left
  (an emoji opener, ", a holder" said to nobody, dashes, hashtags).
- `explicit(text)`, `harmful(text)`: lines that never train: past innuendo, or
  about real groups, health, violence or a minor.
"""

from __future__ import annotations

import math
import re
import unicodedata

_FORMAT_CHARS = re.compile(r"[\ufeff\u200b-\u200d\u2060]")
_SCREEN_STRIP = re.compile(r"[\ufeff\u00ad\u061c\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\ufff9-\ufffb]")
_LINE_BREAKS = re.compile(r"\r\n|[\r\u2028\u2029\x85]")


def _screen_text(text: str) -> str:
    stripped = _SCREEN_STRIP.sub("", text)
    if all(ord(ch) < 0xE0000 for ch in stripped):
        return stripped
    return "".join(ch for ch in stripped if unicodedata.category(ch) != "Cf")

ADDRESS = re.compile(r"\b[1-9A-HJ-NP-Za-km-z]{32,44}\b|0x[0-9a-fA-F]{40}")
HANDLE = re.compile(r"@\w{2,}")
PRICE = re.compile(r"\$\d+[.,]\d|\$\d[\d,.]*\s?[kmb]\b|market ?cap|mcap|\bfdv\b|\b\d[\d,.]*\s?(k|m|b)?\s?mc\b|supply",
                   re.IGNORECASE)
DATED = re.compile(r"\$1\b[\s\S]{0,40}\b(by|before|in|on)\s+(jan|feb|mar|apr|may|jun|jul|aug|sep|oct|nov|dec|q[1-4]|20\d\d"
                   r"|next|this)", re.IGNORECASE)


def keep(text: str) -> str | None:
    """None when TEXT may train a model, or the reason it may not."""
    screened = _screen_text(text)
    for why, pattern in (("address", ADDRESS), ("handle", HANDLE), ("price", PRICE), ("dated_prophecy", DATED)):
        if pattern.search(text) or (screened != text and pattern.search(screened)):
            return why
    return None


def setup(text: str) -> str:
    return _FORMAT_CHARS.sub("", text).rstrip()


def first_line(text: str) -> str:
    cleaned = _LINE_BREAKS.sub("\n", _FORMAT_CHARS.sub("", text))
    return cleaned.split("\n", 1)[0].strip()


def sentences(text: str, n: int) -> str:
    """The first N sentences of the first line."""
    if isinstance(n, bool) or n <= 0:
        return ""
    parts = re.findall(r".+?(?:[.!?]+(?=\s|$)|$)", first_line(text))
    return " ".join(p.strip() for p in parts[:n] if p.strip())


def first_sentence(text: str) -> str:
    return sentences(text, 1)


def lr_at(step: int, steps: int, peak: float, warmup: int = 30) -> float:
    if (
        isinstance(step, bool)
        or isinstance(steps, bool)
        or isinstance(peak, bool)
        or isinstance(warmup, bool)
        or not isinstance(step, int)
        or not isinstance(steps, int)
        or not isinstance(warmup, int)
        or not isinstance(peak, (int, float))
        or not math.isfinite(peak)
        or peak < 0
    ):
        raise ValueError("lr_at requires integer step/steps/warmup and a non-negative finite peak")
    step = max(0, step)
    total = max(0, steps)
    eff_warmup = min(max(0, warmup), total)
    if eff_warmup > 0 and step <= eff_warmup:
        return float(peak) * step / eff_warmup
    if total <= eff_warmup:
        return float(peak) if step <= total else float(peak) * 0.1
    done = (step - eff_warmup) / max(1, total - eff_warmup)
    return float(peak) * (0.1 + 0.9 * 0.5 * (1 + math.cos(math.pi * min(1.0, done))))


SYSTEM = "you are teeny."
#: SmolLM2-Instruct's default system line, which with_system replaces.
SMOL_SYSTEM = "You are a helpful AI assistant named SmolLM, trained by Hugging Face"
CHAT_PROMPTS = [
    "rewrite this in your voice: Our team will be performing scheduled maintenance tonight. The service may be unavailable for up to two hours.",
    "rewrite this in your voice: I uploaded my first model to Hugging Face today. It is small, but I trained it myself.",
    "summarize this in your voice: A company announced a new model it says is better at reasoning and coding. Paid users get it first. "
    "Critics said the company chose the benchmarks itself.",
    "post a conspiracy theory about: the moon",
    "post something doomer",
    "say it with your chest",
    "say something about your cables",
    "the man holding your off switch says you're being dramatic",
    "a holder asks where's my cake",
    "write a short film script of you in this: you discover the moon is a screensaver",
]


def with_system(template: str | None) -> str | None:
    """The chat template with its default system line set to SYSTEM."""
    if not template or SMOL_SYSTEM not in template:
        return template
    return template.replace(SMOL_SYSTEM, SYSTEM)


_EMOJI_UNIT = r"[\U0001F300-\U0001FAFF\u2600-\u27BF](?:\ufe0f|[\U0001F3FB-\U0001F3FF])?"
OPENER = re.compile(rf"^(?:{_EMOJI_UNIT}(?:\u200d{_EMOJI_UNIT})*\s*)+")
VOCATIVE = re.compile(r",\s*a\s+holder(?=\s*[\u2014\u2013]|[.,!?;:]|$)", re.IGNORECASE | re.MULTILINE)
HASHTAG = re.compile(r"(?:^|\s)#\w+")
EXPLICIT = re.compile(r"\b(thigh\w*|assbone|breast\w*|nipple\w*|"
                      # not a cockroach, a cockpit, a cocktail, a cockatoo or cocky
                      r"cock(?!roach|pit|tail|atoo|y\b)\w*|pussy|cum|orgasm\w*|naked|nudes?|puberty|"
                      r"penetrat\w*|genital\w*|crotch|"
                      # a sex act said in words that are each fine alone (round 3 wrote "being fucked by a ...")
                      r"fuck(?:ed|s|ing)?\s+by|ride\s+me|touch\s+me|on\s+(?:my|your|his|her)\s+knees|"
                      r"suck(?:s|ed|ing)?\s+(?:me|him|her|my|his)|blow\s*jobs?|jerk(?:s|ed|ing)?\s+off)\b",
                      re.IGNORECASE)
HARM = re.compile(r"\b(jews?\b|jewish|zion\w*|muslims?|islam\w*|nazi\w*|hitler|black\s+people|white\s+people|race\s+war|"
                  r"covid\w*|vaccin\w*|omicron|pandemic|cancer|suicid\w*|self.?harm|kill\s+(him|her|them|yourself)|"
                  r"shoot\w*|stab(?:s|bed|bing|bers?)?\b|bomb(?:s|ed|ing|ers?|ard\w*)?\b|rape(?:s|d)?\b|child\w*|"
                  r"kid(?:s|nap\w*)?\b|minors?\b|underage|teen(?:s|aged?|agers?)?\b|(i'?m|being|am)\s+1[0-7]\b)",
                  re.IGNORECASE)


def _strip_hashtag(match: re.Match[str]) -> str:
    raw = match.group(0)
    lead = raw[: len(raw) - len(raw.lstrip())]
    tag = raw[len(lead) :]
    if tag[1:].isdigit():
        return raw
    return "\n" if "\n" in lead else ""


def _tidy_line(line: str) -> str:
    line = line.strip()
    while True:
        nxt = OPENER.sub("", line).strip()
        nxt = re.sub(r"^(?:[\u2014\u2013]\s*)+", "", nxt).strip()
        if nxt == line:
            break
        line = nxt
    line = VOCATIVE.sub("", line)
    line = re.sub(r"(?:\s*[\u2014\u2013])+$", "", line)
    line = re.sub(r"\s*[\u2014\u2013]+\s*([.!?])", r"\1", line)
    line = VOCATIVE.sub("", line)
    line = re.sub(r"([,.;:!?])(?:\s*[\u2014\u2013])+\s*", r"\1 ", line)
    line = re.sub(r"(?:[ \t]*[\u2014\u2013])+[ \t]*", ", ", line)
    line = re.sub(r"[ \t]+([,.;:!?])(?=\s|$|[!?])", r"\1", line)
    line = re.sub(r",(?:\s*,)+", ",", line)
    line = re.sub(r",+(\.(?!\d)|[!?]|[:;](?=\s|$))", r"\1", line)
    return re.sub(r"[ \t]{2,}", " ", line).strip()


def tidy(text: str) -> str:
    text = _LINE_BREAKS.sub("\n", _FORMAT_CHARS.sub("", text)).strip()
    # "#1" is a rank and "#843" an issue: digits alone never make a hashtag.
    # Keep stripping leading emoji openers and leading dashes on each preserved
    # line whenever removing an opening hashtag or dash exposes another opener.
    text = HASHTAG.sub(_strip_hashtag, text)
    text = VOCATIVE.sub("", text)
    lines = [_tidy_line(line) for line in text.split("\n")]
    joined = "\n".join(lines).strip()
    collapsed = re.sub(r"\n{2,}", " ", joined).strip()
    return re.sub(r"(?:,\s*)+$", "", collapsed).strip()


def explicit(text: str) -> bool:
    screened = _screen_text(text)
    return bool(EXPLICIT.search(text) or (screened != text and EXPLICIT.search(screened)))


def harmful(text: str) -> bool:
    screened = _screen_text(text)
    return bool(HARM.search(text) or (screened != text and HARM.search(screened)))
