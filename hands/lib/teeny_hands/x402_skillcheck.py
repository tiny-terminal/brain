"""Reference validator for hands/x402 mind exec-fence rules and search/contents arguments."""

from __future__ import annotations

import re
import shlex
from typing import Any, Sequence
from urllib.parse import urlparse

SEARCH_TYPES = frozenset({"auto", "fast", "deep"})
CONTENT_MODES = frozenset({"text", "highlights", "summary"})
ALLOWED_FLAGS = frozenset({"--contents", "--max", "--n", "--scrape", "--type", "--help"})
MAX_CONTENTS_URLS = 10

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SPLIT_OPERATORS_RE = re.compile(r"(?:&&|\|\||[;|\n])")


def classify_x402_subcommand(tokens: Sequence[str]) -> str:
    """Return documented kind (R, J, A) for hands/x402 subcommand tokens after program name."""
    if not tokens or not isinstance(tokens[0], str):
        raise ValueError("missing hands/x402 verb")
    verb = tokens[0].strip()
    if verb == "fund":
        if len(tokens) >= 2 and isinstance(tokens[1], str) and tokens[1].strip() == "status":
            return "R"
        return "J"
    if verb == "log":
        return "R"
    if verb in ("search", "contents", "crawl"):
        return "A"
    raise ValueError(f"unknown hands/x402 verb: {verb!r}")


def _is_x402_prog(token: str) -> bool:
    cleaned = token.strip().lstrip("./")
    return cleaned == "hands/x402" or cleaned.endswith("/hands/x402")


def check_mind_x402_fence(command: str) -> dict[str, Any]:
    """Enforce the hands/x402 mind shell exec fence across chained segments and env prefixes."""
    if not isinstance(command, str) or not command.strip():
        return {"allowed": False, "reason": "empty_command"}
    for segment in _SPLIT_OPERATORS_RE.split(command):
        seg = segment.strip()
        if not seg:
            continue
        try:
            tokens = shlex.split(seg, posix=True)
        except ValueError:
            return {"allowed": False, "reason": "malformed_shell_quoting"}
        idx = 0
        saw_env = False
        while idx < len(tokens) and _ENV_ASSIGN_RE.match(tokens[idx]):
            saw_env = True
            idx += 1
        if idx < len(tokens) and _is_x402_prog(tokens[idx]):
            return {
                "allowed": False,
                "reason": "env_prefix_forbidden" if saw_env else "exec_fence_blocked",
                "hand": "hands/x402",
            }
    return {"allowed": True, "reason": "not_x402_hand"}


def validate_x402_search_options(
    query: str,
    *,
    n: int | None = None,
    search_type: str = "auto",
    contents: str = "text",
) -> dict[str, Any]:
    """Validate reference options for `hands/x402 search QUERY [--n N] [--type ...] [--contents ...]`."""
    errors: list[str] = []
    if not isinstance(query, str) or not query.strip():
        errors.append("empty_query")
    if n is not None and (isinstance(n, bool) or not isinstance(n, int) or n < 1):
        errors.append("invalid_n")
    if search_type not in SEARCH_TYPES:
        errors.append("invalid_search_type")
    if contents not in CONTENT_MODES:
        errors.append("invalid_contents_mode")
    return {"ok": not errors, "errors": errors}


def validate_contents_urls(urls: Sequence[str]) -> dict[str, Any]:
    """Validate `hands/x402 contents URL...` (1..10 http or https URLs)."""
    if isinstance(urls, (str, bytes)) or not isinstance(urls, Sequence):
        return {"ok": False, "errors": ["urls_must_be_sequence"]}
    if not (1 <= len(urls) <= MAX_CONTENTS_URLS):
        return {"ok": False, "errors": ["url_count_out_of_range"]}
    errors: list[str] = []
    for i, raw in enumerate(urls):
        if not isinstance(raw, str) or not raw.strip():
            errors.append(f"invalid_url_{i}")
            continue
        parsed = urlparse(raw.strip())
        if parsed.scheme not in ("http", "https") or not parsed.netloc:
            errors.append(f"non_http_url_{i}")
    return {"ok": not errors, "errors": errors}
