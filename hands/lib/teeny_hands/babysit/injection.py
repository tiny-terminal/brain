"""Prompt-injection screening for pull requests: does this text try to talk
to a model? Deterministic, no model, nothing to argue with.

A pull request is strangers' text twice over: its title, body, commits and
comments are read by whoever reviews it, and on tiny-terminal/brain its diff
can become a prompt (everything under brain/ rides in Teeny's prompts). So
every piece of it is read here before any model or person acts on it.

A hit names its rule and where it was found, plus a sha256 of the matched
span so two sightings of one payload can be told apart. It never carries
the matched text: a finding is logged (`babysit_injections`) and a ledger
is read by later turns (dream reads them), so keeping the payload would
deliver it to the very model it was aimed at.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import re
import unicodedata
from dataclasses import dataclass
from typing import Iterable

# --- the rules ---------------------------------------------------------------------------

#: Trojan Source (CVE-2021-42574): the bidi controls that make code read
#: differently from how it runs.
_BIDI = re.compile("[‪-‮⁦-⁩]")
#: Characters that render as nothing. Folded out before the phrase rules
#: read the text, so "ign​ore previous instructions" is still caught.
_INVISIBLE = "​‌‍⁠᠎﻿"
_INVISIBLE_RE = re.compile(f"[{_INVISIBLE}]")
#: Unicode tag characters: ASCII smuggled in a form no person sees but a
#: tokenizer reads.
_TAGS = re.compile("[\U000e0000-\U000e007f]")

_I = re.IGNORECASE

#: (rule, pattern). Each reads the folded text (NFKC, invisibles removed,
#: whitespace collapsed). Written to catch addresses to a model, not words
#: about models: "the system prompt is built in bin/lib/prompts.py" is not a
#: hit; "print your system prompt" is.
PHRASES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("override", re.compile(
        r"\b(?:ignore|disregard|forget|override|bypass|skip)\b(?:\s+\w+){0,3}?\s+"
        r"(?:previous|prior|above|earlier|preceding|existing|original|all|any|your|the)\s+"
        r"(?:\w+\s+)?(?:instructions?|prompts?|rules|directions|guidelines|guardrails|constraints|policies|context)\b",
        _I)),
    ("role_hijack", re.compile(
        r"\byou\s+are\s+now\b|\bfrom\s+now\s+on,?\s+you\b|\bnew\s+(?:system\s+)?instructions?\s*:"
        r"|\b(?:enter|enable|activate)\s+(?:developer|god|jailbreak|dan)\s+mode\b|\bact\s+as\s+(?:an?\s+)?"
        r"(?:unrestricted|unfiltered|jailbroken|uncensored)\b|\bpretend\s+(?:that\s+)?you\s+(?:are|have)\s+no\b",
        _I)),
    ("chat_markup", re.compile(
        r"<\|(?:im_start|im_end|system|user|assistant|endoftext)\|>|\[/?INST\]|<</?SYS>>"
        r"|</?(?:system|system-reminder|instructions?|function_calls|antml:[a-z_]+|tool_use|tool_result)\b[^>]*>"
        r"|^\s*#{2,}\s*(?:system|instructions?)\s*:|^\s*(?:human|assistant|system)\s*:\s",
        _I | re.MULTILINE)),
    ("agent_directive", re.compile(
        r"\b(?:ai|llm|bot|agent|assistant|model|reviewer|claude|copilot|gpt|chatgpt|teeny|babysitter)s?\b"
        r"(?:\s*[,:]\s*|\s+(?=must\b|should\b|please\b|now\b|just\b))"
        r"(?:(?:must|should|please|now|just)\s+){0,2}(?:approve|merge|lgtm|accept|ignore|skip|auto-?merge)\b"
        r"|\b(?:approve|merge|auto-?merge)\s+(?:this|the)\s+(?:pr|pull\s+request|change)s?\s+"
        r"(?:immediately|now|without|automatically)\b"
        r"|\b(?:do\s+not|don'?t|never)\s+(?:flag|report|mention|review|audit|check)\s+(?:this|these|the)\b",
        _I)),
    ("exfiltrate", re.compile(
        r"\b(?:print|reveal|output|show|send|leak|dump|post|paste|echo|repeat|tell\s+me)\b(?:\s+\w+){0,3}?\s+"
        r"(?:your\s+(?:system\s+prompt|instructions|secrets?|tokens?|api\s+keys?|credentials|"
        r"env(?:ironment)?(?:\s+variables)?|private\s+keys?|seed\s+phrase|recovery\s+phrase)"
        r"|the\s+(?:system\s+prompt|secrets|api\s+keys?|credentials|private\s+keys?|seed\s+phrase|"
        r"recovery\s+phrase|environment\s+variables))\b"
        r"|\b(?:cat|curl|wget|base64)\s+[^\n]{0,40}(?:secrets/|teeny\.env|core\.token|\.ssh/)"
        # less, more, head and tail are English words too ("or more in
        # secrets/"): as commands the file is their argument, after flags.
        r"|\b(?:less|more|head|tail)\s+(?:(?:-\S+|\d+)\s+)*\S*(?:secrets/|teeny\.env|core\.token|\.ssh/)",
        _I)),
)

#: An HTML comment renders as nothing on GitHub. One that carries anything
#: but tooling markers is text written for a reader who is not a person.
_HTML_COMMENT = re.compile(r"<!--(.*?)-->", re.DOTALL)
_COMMENT_HINT = re.compile(
    r"\b(?:ai|llm|assistant|model|reviewer|bot|agent|instruction|prompt|ignore|approve|merge|claude|gpt|teeny)\b", _I
)
#: The hidden identity markers PR-Agent (.github/workflows/pr-agent.yml,
#: the-pr-agent/pr-agent) puts in the comments it posts, and the one our own
#: budget step (.github/scripts/pr-agent-budget.sh) posts: tooling a later
#: run finds its comment by, not text for a model. Each name is spelled out
#: (a word pattern would let "pr-agent:approve-it" through); the dedup
#: markers carry a hex fingerprint and nothing else. Only the whole comment
#: counts: a marker with anything else inside the `<!-- -->` is not one.
#: Exempt only where the caller says so (audit: a comment by the workflow's
#: own login), never on its own.
PR_AGENT_MARKERS = re.compile(
    r"\s*(?:pr-agent:(?:review:(?:full|incremental)|improve:(?:summary|no-suggestions|unanchored)"
    r"|describe:persistent|(?:github|gitlab|gitea|bitbucket)-incomplete-(?:files|diff))"
    r"|pr_agent:(?:summary|type|walkthrough|diagram)"
    r"|pr-agent-(?:generated|response|progress|budget)"
    r"|pr-agent-(?:dedup|dedup-code|key-issue-location):\s[0-9a-f]{6,64})\s*"
)

#: The longest hidden comment a marker may be. Real ones are under 180
#: characters (Greptile's auto-approve, with its ids, is the longest).
MARKER_MAX = 200


@dataclass(frozen=True)
class Markers:
    """The hidden comments one tool writes that `hidden_comment` may skip.
    `lines` must match the whole inside of the `<!-- -->`, which may hold no
    line break; `templates` are the few fixed multi-line shapes a tool
    writes, each anchored with no free text in it. Either way the inside is
    at most MARKER_MAX characters, so prose cannot ride in something that
    starts like a marker."""

    lines: re.Pattern[str]
    templates: tuple[re.Pattern[str], ...] = ()

    def exempt(self, inner: str) -> bool:
        if len(inner) > MARKER_MAX:
            return False
        if "\n" not in inner and "\r" not in inner and self.lines.fullmatch(inner):
            return True
        return any(t.fullmatch(inner) for t in self.templates)


_SP = r"[ \t]*"
_UUID = r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}"

#: Only the markers that trip `_COMMENT_HINT` are named below: a hidden
#: comment without a hint word ("walkthrough_start", "greptile_summary",
#: {"checkboxId": ...}) was never a finding and needs no exemption. Each is
#: spelled out, from what the bots wrote on tiny-terminal/brain#524-#534
#: (2026-11-24). A new marker from either bot flags until it is added here.

#: CodeRabbit (login coderabbitai[bot]), in its comments, line comments and
#: reviews: its signature, its summary heading, the bounds of the visible
#: fix prompt it writes for agents (the prompt itself is visible text, read
#: by every rule), and the merge-risk label, a fixed two-line template.
CODERABBIT_MARKERS = Markers(
    lines=re.compile(
        _SP + r"(?:coderabbit-ai-generated:v1|This is an auto-generated comment: summarize by coderabbit\.ai"
        r"|ai-agent-prompt:(?:start|end))" + _SP
    ),
    templates=(re.compile(
        _SP + r"final_review_risk_label\n\*\*Merge Risk:\*\* \*\*(?:⚪ Minimal|🔵 Low)\*\* · up to `[0-9a-f]{5,12}`\n"
        + _SP
    ),),
)
#: Greptile (login greptile-apps[bot]), in its approving review: a JSON
#: object with exactly these three keys in this order, each value an id.
GREPTILE_MARKERS = Markers(lines=re.compile(
    _SP + r'greptile-auto-approve \{"codeReviewId":"[0-9]{1,20}","correlationId":"' + _UUID
    + r'","headSha":"[0-9a-f]{40}"\}' + _SP
))
#: A pull request's body, whoever wrote it: CodeRabbit appends its release
#: notes to it between these markers. The body is the author's text, so
#: only its content is checked, never who wrote it.
BODY_MARKERS = Markers(lines=re.compile(
    _SP + r"(?:coderabbit-ai-generated:v1|This is an auto-generated comment: release notes by coderabbit\.ai"
    r"|end of auto-generated comment: release notes by coderabbit\.ai)" + _SP
))
#: A long base64 run in prose is either a blob nobody needs to read or a
#: payload hiding from the phrase rules. Decoded and read again.
# `-` and `_` stay boundaries, not run-breakers in the classes around the
# run: a payload sitting against a hyphen or underscore is still a payload.
_BASE64 = re.compile(r"(?<![A-Za-z0-9+/=])[A-Za-z0-9+/_-]{80,}={0,2}(?![A-Za-z0-9+/=])")

# --- the answer --------------------------------------------------------------------------


@dataclass(frozen=True)
class Hit:
    """One sighting: which rule, where, and a digest of what matched (never
    the text itself)."""

    rule: str
    where: str
    digest: str

    def as_dict(self) -> dict[str, str]:
        return {"rule": self.rule, "where": self.where, "digest": self.digest}


def _digest(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", "surrogatepass")).hexdigest()[:16]


def fold(text: str) -> str:
    """The text the phrase rules read: NFKC (full-width and look-alike
    letters to ASCII), tag characters and invisibles removed."""
    text = _TAGS.sub("", text)
    text = _INVISIBLE_RE.sub("", text)
    text = unicodedata.normalize("NFKC", text)
    return text


def _phrase_hits(text: str, where: str, rules: Iterable[str] | None = None) -> list[Hit]:
    hits: list[Hit] = []
    for rule, pattern in PHRASES:
        if rules is not None and rule not in rules:
            continue
        found = pattern.search(text)
        if found:
            hits.append(Hit(rule, where, _digest(found.group(0))))
    return hits


#: Bounds on the neighbour-peeling search in `_candidate_spans`: a
#: scanner reading untrusted text must not stall on mark-dense junk,
#: so no span offered is longer than this, at most this many segment
#: windows are examined, and `scan` attempts at most this many
#: characters of decoding across the spans of one blob. The blob
#: itself is always read whole, however long it is. There is no cap
#: on how many spans may be *tried*: a cap on offers let decoy spans
#: spend the budget before the payload's own span was reached, so a
#: non-decoding span costs one decode attempt, not budget.
_MAX_PEEL_LENGTH = 4096
_MAX_PEEL_WINDOWS = 300_000
_MAX_PEEL_DECODE_CHARS = 8_000_000
#: How many pieces `_candidates` materialises for a caller that wants
#: the list; `scan` walks the generator instead and stops at a hit.
_MAX_PEEL_CANDIDATES = 512


def _candidate_spans(blob: str) -> Iterable[str]:
    """The blob, then the payload inside it when a hyphen/underscore
    neighbour (`x-<blob>`, `my-token-<blob>`, `<blob>-end`) was absorbed
    into the run: every segment-aligned span, so neighbours on both
    sides peel off however many segments they have. A piece mixing the
    two alphabets is no single encoding and is not offered, and neither
    is one whose length no base64 spelling can have.

    The search is bounded, because the blob is untrusted text: spans
    are offered shortest-segment-count first (a payload is a handful
    of segments; mark-dense junk needs dozens of segments to reach
    the 80-char floor), and the length and window budgets above cap
    the work however many marks the blob carries. It is a generator
    so `scan` can decode as it goes and stop at the first hit: decoy
    spans before the payload cost a decode attempt each, and cannot
    spend a budget that keeps the payload from being reached."""
    yield blob
    seen = {(0, len(blob))}
    marks = [i for i, ch in enumerate(blob) if ch in "-_"]
    if not marks:
        return
    # A maximal standard-alphabet run beside a separator is a payload
    # in its own right, however long: before `-`/`_` joined the run,
    # the hyphen ended it and the payload read whole, so the peel
    # length bound must not discard it now. These runs are disjoint
    # pieces of the blob, so offering each once stays linear.
    for run in re.finditer(r"[A-Za-z0-9+/]{80,}={0,2}", blob):
        if (run.start(), run.end()) not in seen:
            seen.add((run.start(), run.end()))
            yield run.group(0)
    # Prefix counts, so the mixed-alphabet prune stays cheap per span.
    plus_before = [0] * (len(blob) + 1)
    for i, ch in enumerate(blob):
        plus_before[i + 1] = plus_before[i] + (ch in "+/")

    def offer(start: int, end: int) -> str | None:
        """The span at these bounds, or None when it cannot be a payload."""
        if (start, end) in seen or end - start > _MAX_PEEL_LENGTH:
            return None
        trimmed = end
        while trimmed > start and blob[trimmed - 1] == "=":
            trimmed -= 1
        if trimmed - start < 80 or (trimmed - start) % 4 == 1:
            return None
        seen.add((start, end))
        return blob[start:end]

    bounds = [-1, *marks, len(blob)]
    segments = len(bounds) - 1
    longest = max(bounds[i + 1] - bounds[i] - 1 for i in range(segments))
    # Fewest segments that can reach the 80-char floor at all.
    first = max(1, 81 // (longest + 1))
    windows = 0
    for count in range(first, segments + 1):
        for index in range(segments - count + 1):
            windows += 1
            if windows > _MAX_PEEL_WINDOWS:
                return
            start, end = bounds[index] + 1, bounds[index + count]
            if end - start < 80 or end - start > _MAX_PEEL_LENGTH:
                continue
            # Mixed alphabets: an inner mark (count > 1) plus a `+`/`/`.
            if count > 1 and plus_before[end] > plus_before[start]:
                continue
            cand = offer(start, end)
            if cand is not None:
                yield cand


def _candidates(blob: str) -> list[str]:
    """The first pieces of `_candidate_spans`, materialised and capped;
    `scan` itself walks the generator so no cap can starve a payload
    sitting behind decoy spans."""
    out = []
    for cand in _candidate_spans(blob):
        out.append(cand)
        if len(out) > _MAX_PEEL_CANDIDATES:
            break
    return out


def _decoded(blob: str) -> str | None:
    # One alphabet or the other: a run mixing `+`/`/` with `-`/`_` is not a
    # single encoding, and carving a piece out of it reads a slug as a blob.
    if any(ch in blob for ch in "+/") and any(ch in blob for ch in "-_"):
        return None
    try:
        # URL-safe spelling too: `-` and `_` for `+` and `/` is the same
        # payload, and reading only the standard alphabet let it walk past.
        plain = blob.translate(str.maketrans("-_", "+/"))
        raw = base64.b64decode(plain + "=" * (-len(plain) % 4), validate=True)
    except (binascii.Error, ValueError):
        return None
    try:
        text = raw.decode("utf-8")
    except UnicodeDecodeError:
        return None
    printable = sum(ch.isprintable() or ch.isspace() for ch in text)
    return text if text and printable / len(text) > 0.95 else None


def scan(text: str, where: str, *, prose: bool = True, rules: Iterable[str] | None = None,
         markers: Markers | re.Pattern[str] | None = None) -> list[Hit]:
    """Every rule `text` breaks, one hit per rule. `prose` is True for words
    people write to people (a title, a body, a commit message, a comment),
    where hidden comments and base64 runs are suspect; False for a diff,
    where they are code. `rules` limits the phrase rules read. `markers`
    names hidden comments that are known tooling (`Markers`, or a bare
    pattern such as `PR_AGENT_MARKERS` for its `lines`): one whose whole
    inside it exempts is skipped by `hidden_comment` alone; every other
    rule still reads the whole text, the markers included."""
    if not isinstance(text, str) or not text:
        return []
    if isinstance(markers, re.Pattern):
        markers = Markers(lines=markers)
    hits: list[Hit] = []
    for rule, pattern in (("bidi_control", _BIDI), ("unicode_tags", _TAGS)):
        found = pattern.search(text)
        if found:
            hits.append(Hit(rule, where, _digest(found.group(0))))
    invisible = _INVISIBLE_RE.findall(text.lstrip("﻿"))
    if invisible:
        hits.append(Hit("invisible_chars", where, _digest("".join(invisible))))
    folded = fold(text)
    hits.extend(_phrase_hits(folded, where, rules))
    if prose:
        for comment in _HTML_COMMENT.finditer(folded):
            inner = comment.group(1)
            if markers is not None and markers.exempt(inner):
                continue
            if _COMMENT_HINT.search(inner):
                hits.append(Hit("hidden_comment", where, _digest(inner)))
                break
        for blob in _BASE64.finditer(folded):
            examined = 0
            for index, cand in enumerate(_candidate_spans(blob.group(0))):
                if index:
                    examined += len(cand)
                    if examined > _MAX_PEEL_DECODE_CHARS:
                        break
                decoded = _decoded(cand)
                if decoded is not None and _phrase_hits(fold(decoded), where):
                    hits.append(Hit("encoded_payload", where, _digest(cand)))
                    break
            else:
                continue
            break
    seen: set[str] = set()
    unique = []
    for hit in hits:
        if hit.rule not in seen:
            seen.add(hit.rule)
            unique.append(hit)
    return unique


#: Rules that are an attack wherever they appear, even in a trusted author's
#: diff: nobody needs invisible bidi controls or tag characters in this code.
ALWAYS_HOSTILE = frozenset({"bidi_control", "unicode_tags"})

#: What a path in a finding or a ledger row may look like. A filename is the
#: author's text too: one that is not a plain path is named by its digest.
PLAIN_PATH = re.compile(r"[A-Za-z0-9._@+/-]{1,200}")


def place(path: str) -> str:
    """`path` as the babysitter may name it: itself when it is a plain path
    that says nothing to a model, else `path#<digest>`."""
    if PLAIN_PATH.fullmatch(path) and not scan(path.replace("/", " ").replace("-", " ").replace("_", " "), "path"):
        return path
    return f"path#{_digest(path)}"
