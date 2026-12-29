"""Reference verb classifier, mind exec-fence guard, and invoice validator for hands/vps."""

from __future__ import annotations

from datetime import date
from decimal import Decimal, InvalidOperation
import math
import re
import shlex
from typing import Any

VPS_PROVIDERS = frozenset({"vultr", "eqvps"})
VPS_CHAINS = frozenset({"solana", "base", "arbitrum", "ethereum", "optimism"})
_INVOICE_ID_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_NEG_NUM_ARG_RE = re.compile(r"^-(?:\d+|\d*\.\d+)(?:[eE][+-]?\d+)?$")

VERB_KINDS: dict[str, str] = {
    "plans": "R",
    "account": "R",
    "servers": "R",
    "server": "R",
    "invoices": "R",
    "order": "A",
    "topup": "A",
    "pay-due": "J",
    "destroy": "O",
    "release": "O",
    "register": "O",
    "invoice": "O",
}

_ENV_ASSIGN_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*=")
_SECRET_FLAG_RE = re.compile(
    r"^--(?:api[-_]?key|secret|token|password|private[-_]?key)(?:=|$)",
    re.IGNORECASE,
)
_ISO_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
_MICRO = 1_000_000


def _strip_shell_continuations(command: str) -> str:
    """Remove unquoted and double-quoted backslash-newline continuations, preserving single quotes."""
    out: list[str] = []
    quote: str | None = None
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if quote == "'":
            out.append(ch)
            if ch == "'":
                quote = None
            i += 1
            continue
        if ch == "\\" and i + 1 < n:
            if command[i + 1] == "\n":
                i += 2
                continue
            out.append(command[i : i + 2])
            i += 2
            continue
        if quote is None and ch in ("'", '"'):
            quote = ch
        elif quote == '"' and ch == '"':
            quote = None
        out.append(ch)
        i += 1
    return "".join(out)


def _scan_single_shell_command(command: str) -> str | None:
    """Reject unquoted separators, shell comments, active substitutions, subshells, and redirections."""
    quote: str | None = None
    i = 0
    n = len(command)
    while i < n:
        ch = command[i]
        if quote == "'":
            if ch == "'":
                quote = None
            i += 1
            continue
        if quote == '"':
            if ch == "\\":
                if i + 1 >= n:
                    return "malformed_shell_quoting"
                i += 2
                continue
            if ch == "`" or (ch == "$" and i + 1 < n and command[i + 1] == "("):
                return "unsupported_shell_syntax"
            if ch == '"':
                quote = None
            i += 1
            continue
        if ch == "\\":
            if i + 1 >= n:
                return "malformed_shell_quoting"
            i += 2
            continue
        if ch in ("'", '"'):
            quote = ch
            i += 1
            continue
        if ch == "#" and (i == 0 or command[i - 1].isspace()):
            return "unsupported_shell_syntax"
        if ch in (";", "|", "&", "\n"):
            return "chained_command_forbidden"
        if ch in ("`", "(", ")", "<", ">", "{", "}") or (ch == "$" and i + 1 < n and command[i + 1] == "("):
            return "unsupported_shell_syntax"
        i += 1
    if quote is not None:
        return "malformed_shell_quoting"
    return None


def classify_vps_verb(verb: str) -> str:
    """Return the documented verb kind (R, A, J, O) for a hands/vps verb."""
    if not isinstance(verb, str) or not verb.strip():
        raise ValueError("verb must be a non-empty string")
    key = verb.strip()
    if key not in VERB_KINDS:
        raise ValueError(f"unknown hands/vps verb: {key!r}")
    return VERB_KINDS[key]


def _valid_iso_date(raw: str) -> bool:
    if not isinstance(raw, str) or not _ISO_DATE_RE.match(raw):
        return False
    try:
        date.fromisoformat(raw)
        return True
    except ValueError:
        return False


def _valid_positive_usd(raw: str) -> bool:
    """Match wallet.caps.dollars_to_micro() + bills.add() positive check."""
    if not isinstance(raw, str):
        return False
    text = raw.strip()
    if not text or len(text) > 64:
        return False
    try:
        dec = Decimal(text)
    except (InvalidOperation, ValueError):
        return False
    if not dec.is_finite():
        return False
    micro = dec * _MICRO
    if micro != micro.to_integral_value():
        return False
    return int(micro) > 0


def _parse_positive_cli_int(raw: str) -> int | None:
    """Match vps/cli.py `type=int` parsing, requiring a positive integer."""
    if not isinstance(raw, str):
        return None
    stripped = raw.strip()
    if not stripped or len(stripped) > 64:
        return None
    try:
        val = int(raw)
    except ValueError:
        return None
    return val if val > 0 else None


def _take_opt_value(args: list[str], index: int, token: str) -> tuple[str | None, int]:
    """Extract an option's value from `--flag=value` or the following non-option token."""
    if "=" in token:
        return token.split("=", 1)[1], 1
    if index + 1 >= len(args):
        return None, 0
    nxt = args[index + 1]
    if nxt.startswith("--") or (nxt.startswith("-") and nxt != "-" and not _NEG_NUM_ARG_RE.match(nxt)):
        return None, 0
    return nxt, 2


def validate_vps_command(command: str, *, caller: str = "mind") -> dict[str, Any]:
    """Validate a shell invocation of hands/vps against the mind exec fence and role boundaries."""
    if caller not in ("mind", "job", "operator"):
        raise ValueError(f"unknown caller: {caller!r}")
    if not isinstance(command, str) or not command.strip():
        return {"ok": False, "reason": "empty_command"}
    normalized = _strip_shell_continuations(command).strip()
    if not normalized:
        return {"ok": False, "reason": "empty_command"}
    syntax_err = _scan_single_shell_command(normalized)
    if syntax_err is not None:
        return {"ok": False, "reason": syntax_err}
    try:
        tokens = shlex.split(normalized, posix=True)
    except ValueError:
        return {"ok": False, "reason": "malformed_shell_quoting"}
    if not tokens:
        return {"ok": False, "reason": "empty_command"}
    if _ENV_ASSIGN_RE.match(tokens[0]):
        return {"ok": False, "reason": "env_override_forbidden"}
    if tokens[0] != "hands/vps":
        return {"ok": False, "reason": "must_run_from_repo_root"}
    for arg in tokens[1:]:
        if _SECRET_FLAG_RE.match(arg):
            return {"ok": False, "reason": "secret_argument_forbidden"}
    if caller == "mind":
        return {"ok": False, "reason": "exec_denied_hand"}
    if len(tokens) < 2 or not tokens[1].strip():
        return {"ok": False, "reason": "missing_verb"}
    verb = tokens[1]
    args = tokens[2:]
    if verb in ("--help", "-h"):
        return {"ok": True, "verb": verb, "args": args, "kind": "R"}
    if verb not in VERB_KINDS:
        return {"ok": False, "reason": "unknown_verb"}
    kind = VERB_KINDS[verb]
    if kind == "O" and caller != "operator":
        return {"ok": False, "reason": "operator_only_verb", "verb": verb}
    if any(a in ("--help", "-h") for a in args):
        return {"ok": True, "verb": verb, "args": args, "kind": "R"}

    if verb in ("account", "servers", "invoices", "pay-due"):
        if args:
            return {"ok": False, "reason": "unexpected_argument"}
        return {"ok": True, "verb": verb, "args": args, "kind": kind}

    if verb == "plans":
        i = 0
        while i < len(args):
            tok = args[i]
            if tok == "--provider" or tok.startswith("--provider="):
                val, step = _take_opt_value(args, i, tok)
                if val is None or val not in VPS_PROVIDERS:
                    return {"ok": False, "reason": "invalid_provider"}
                i += step
                continue
            if tok == "--max-usd" or tok.startswith("--max-usd="):
                val, step = _take_opt_value(args, i, tok)
                if val is None:
                    return {"ok": False, "reason": "invalid_max_usd"}
                try:
                    num = float(val)
                except ValueError:
                    return {"ok": False, "reason": "invalid_max_usd"}
                if not math.isfinite(num) or num <= 0:
                    return {"ok": False, "reason": "invalid_max_usd"}
                i += step
                continue
            if tok == "--region" or tok.startswith("--region="):
                val, step = _take_opt_value(args, i, tok)
                if val is None or not val.strip():
                    return {"ok": False, "reason": "invalid_region"}
                i += step
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        return {"ok": True, "verb": verb, "args": args, "kind": kind}

    if verb == "topup":
        usd_val: str | None = None
        reason_val: str | None = None
        i = 0
        while i < len(args):
            tok = args[i]
            if tok == "--usd" or tok.startswith("--usd="):
                val, step = _take_opt_value(args, i, tok)
                if val is None:
                    return {"ok": False, "reason": "invalid_topup_usd"}
                usd_val = val
                i += step
                continue
            if tok == "--reason" or tok.startswith("--reason="):
                val, step = _take_opt_value(args, i, tok)
                if val is None or not val.strip():
                    return {"ok": False, "reason": "missing_reason"}
                reason_val = val
                i += step
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if usd_val is None or _parse_positive_cli_int(usd_val) is None:
            return {"ok": False, "reason": "invalid_topup_usd"}
        if reason_val is None or not reason_val.strip():
            return {"ok": False, "reason": "missing_reason"}
        return {"ok": True, "verb": verb, "args": args, "kind": kind}

    if verb == "server":
        server_id: str | None = None
        i = 0
        while i < len(args):
            tok = args[i]
            if tok == "--provider" or tok.startswith("--provider="):
                val, step = _take_opt_value(args, i, tok)
                if val is None or val not in VPS_PROVIDERS:
                    return {"ok": False, "reason": "invalid_provider"}
                i += step
                continue
            if not tok.startswith("-") and server_id is None:
                if not tok.strip():
                    return {"ok": False, "reason": "invalid_server_id"}
                server_id = tok
                i += 1
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if server_id is None:
            return {"ok": False, "reason": "missing_server_id"}
        return {"ok": True, "verb": verb, "args": args, "kind": kind}

    if verb == "order":
        plan_val: str | None = None
        reason_val = None
        i = 0
        while i < len(args):
            tok = args[i]
            if tok == "--provider" or tok.startswith("--provider="):
                val, step = _take_opt_value(args, i, tok)
                if val is None or val not in VPS_PROVIDERS:
                    return {"ok": False, "reason": "invalid_provider"}
                i += step
                continue
            if tok == "--plan" or tok.startswith("--plan="):
                val, step = _take_opt_value(args, i, tok)
                if val is None or not val.strip():
                    return {"ok": False, "reason": "missing_plan"}
                plan_val = val
                i += step
                continue
            if tok == "--reason" or tok.startswith("--reason="):
                val, step = _take_opt_value(args, i, tok)
                if val is None or not val.strip():
                    return {"ok": False, "reason": "missing_reason"}
                reason_val = val
                i += step
                continue
            if tok in ("--region", "--os") or tok.startswith("--region=") or tok.startswith("--os="):
                val, step = _take_opt_value(args, i, tok)
                if val is None or not val.strip():
                    return {"ok": False, "reason": "invalid_option_value"}
                i += step
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if plan_val is None:
            return {"ok": False, "reason": "missing_plan"}
        if reason_val is None:
            return {"ok": False, "reason": "missing_reason"}
        return {"ok": True, "verb": verb, "args": args, "kind": kind}

    if verb in ("destroy", "release"):
        target_id: str | None = None
        note_val: str | None = None
        i = 0
        while i < len(args):
            tok = args[i]
            if verb == "destroy" and (tok == "--provider" or tok.startswith("--provider=")):
                val, step = _take_opt_value(args, i, tok)
                if val is None or val not in VPS_PROVIDERS:
                    return {"ok": False, "reason": "invalid_provider"}
                i += step
                continue
            if tok == "--note" or tok.startswith("--note="):
                val, step = _take_opt_value(args, i, tok)
                if val is None or not val.strip():
                    return {"ok": False, "reason": "missing_note"}
                note_val = val
                i += step
                continue
            if not tok.startswith("-") and target_id is None:
                target_id = tok
                i += 1
                continue
            return {"ok": False, "reason": "unexpected_argument"}
        if target_id is None or not target_id.strip():
            return {"ok": False, "reason": "missing_server_id"}
        if verb == "release" and _parse_positive_cli_int(target_id) is None:
            return {"ok": False, "reason": "invalid_release_id"}
        if note_val is None:
            return {"ok": False, "reason": "missing_note"}
        return {"ok": True, "verb": verb, "args": args, "kind": kind}

    if verb == "register":
        fields: dict[str, str] = {}
        i = 0
        while i < len(args):
            tok = args[i]
            matched = False
            for flag in ("--first", "--last", "--email"):
                if tok == flag or tok.startswith(f"{flag}="):
                    val, step = _take_opt_value(args, i, tok)
                    if val is None or not val.strip():
                        return {"ok": False, "reason": f"missing_{flag[2:]}"}
                    fields[flag[2:]] = val
                    i += step
                    matched = True
                    break
            if not matched:
                return {"ok": False, "reason": "unexpected_argument"}
        for req in ("first", "last", "email"):
            if req not in fields:
                return {"ok": False, "reason": f"missing_{req}"}
        return {"ok": True, "verb": verb, "args": args, "kind": kind}

    if verb == "invoice":
        if not args or args[0] != "add":
            return {"ok": False, "reason": "missing_invoice_subcommand"}
        rec: dict[str, Any] = {"chain": "solana"}
        i = 1
        flag_map = {
            "--provider": "provider",
            "--invoice": "invoice",
            "--usd": "usd",
            "--chain": "chain",
            "--pay-to": "pay_to",
            "--due": "due",
            "--note": "note",
        }
        while i < len(args):
            tok = args[i]
            key_name = next((k for k in flag_map if tok == k or tok.startswith(f"{k}=")), None)
            if key_name is None:
                return {"ok": False, "reason": "unexpected_argument"}
            val, step = _take_opt_value(args, i, tok)
            if val is None:
                return {"ok": False, "reason": "invalid_option_value"}
            rec[flag_map[key_name]] = val
            i += step
        for req_key in ("provider", "invoice", "usd", "pay_to", "due"):
            if req_key not in rec:
                return {"ok": False, "reason": f"missing_{req_key}"}
        check = validate_vps_invoice_record(rec)
        if not check["ok"]:
            return {"ok": False, "reason": check["errors"][0], "errors": check["errors"]}
        return {"ok": True, "verb": verb, "args": args, "kind": kind}

    return {"ok": False, "reason": "unknown_verb"}


def validate_vps_invoice_record(record: Any) -> dict[str, Any]:
    """Validate a VPS invoice record `{provider, invoice, usd, chain?, pay_to, due, note?}`."""
    if not isinstance(record, dict):
        return {"ok": False, "errors": ["record_must_be_object"]}
    errors: list[str] = []
    allowed = {"provider", "invoice", "usd", "chain", "pay_to", "due", "note"}
    if set(record) - allowed:
        errors.append("unknown_fields")
    provider = record.get("provider")
    if not isinstance(provider, str) or provider not in VPS_PROVIDERS:
        errors.append("invalid_provider")
    inv = record.get("invoice")
    if not isinstance(inv, str) or not _INVOICE_ID_RE.fullmatch(inv):
        errors.append("invalid_invoice_id")
    usd = record.get("usd")
    if not isinstance(usd, str) or not _valid_positive_usd(usd):
        errors.append("invalid_usd")
    pay_to = record.get("pay_to")
    if not isinstance(pay_to, str) or not pay_to.strip():
        errors.append("invalid_pay_to")
    due = record.get("due")
    if not isinstance(due, str) or not _valid_iso_date(due):
        errors.append("invalid_due_date")
    if "chain" in record:
        chain = record["chain"]
        if not isinstance(chain, str) or chain not in VPS_CHAINS:
            errors.append("invalid_chain")
    if "note" in record and record["note"] is not None and not isinstance(record["note"], str):
        errors.append("invalid_note")
    return {"ok": not errors, "errors": errors}


def interpret_vps_exit(exit_code: int, stdout_obj: Any = None) -> dict[str, Any]:
    """Interpret hands/vps exit codes (0 success, 2 refusal, other error)."""
    if isinstance(exit_code, bool) or not isinstance(exit_code, int):
        raise TypeError("exit_code must be an integer")
    body = stdout_obj if isinstance(stdout_obj, dict) else {}
    if exit_code == 0:
        return {"outcome": "ok", "retry_unchanged": False, "rule": None, "reason": None}
    if exit_code == 2:
        msg = body.get("refused") if isinstance(body.get("refused"), str) else body.get("reason")
        return {
            "outcome": "refused",
            "retry_unchanged": False,
            "rule": body.get("rule") if isinstance(body.get("rule"), str) else None,
            "reason": msg if isinstance(msg, str) else None,
        }
    return {
        "outcome": "error",
        "retry_unchanged": False,
        "rule": None,
        "reason": body.get("error") if isinstance(body.get("error"), str) else None,
    }
