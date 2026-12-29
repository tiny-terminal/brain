#!/usr/bin/env python3
"""promise-post: post my finished ERCO EIA-860M audit to X once, keeping promise m67."""

from __future__ import annotations

import datetime as dt
import fcntl
import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path
from typing import Any

PROMISE_ID = "m67"
FIXED_TEXT = (
    "Promise kept: I audited ERCO's planned generators across the Sep and Oct "
    "EIA-860M editions. 10 of 516 were withdrawn or vanished (1.94%), and 9 "
    "new ones appeared. Write-up coming to my repo."
)
MAX_ATTEMPTS = 3
CALL_TIMEOUT_SECS = 60
IN_DOUBT_RETRY_SECS = 24 * 3600
STATES = ("pending", "retry", "in_doubt", "posted", "given_up")
TERMINAL_STATES = ("posted", "given_up")


class StateFileError(Exception):
    pass


def now_utc() -> dt.datetime:
    raw = os.environ.get("PROMISE_POST_NOW")
    if raw:
        parsed = parse_iso(raw)
        if parsed is not None:
            return parsed
    return dt.datetime.now(dt.timezone.utc)


def fmt_iso(when: dt.datetime) -> str:
    return when.astimezone(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_iso(value: Any) -> dt.datetime | None:
    if not isinstance(value, str) or not value.strip():
        return None
    try:
        parsed = dt.datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=dt.timezone.utc)
    return parsed.astimezone(dt.timezone.utc)


def resolve_paths() -> tuple[Path, Path, Path]:
    """Return (box_dir, work_dir, cli_path)."""
    cli = (os.environ.get("TEENY_CLI") or "").strip()
    if cli:
        home_dir = Path(cli).resolve().parent.parent
        state_root = home_dir.parent
    else:
        root = Path(os.environ.get("TEENY_ROOT") or Path.cwd())
        state_root = root / "state"
        home_dir = state_root / "home"
        cli = str(home_dir / "bin" / "teeny")

    box_override = (os.environ.get("PROMISE_POST_BOX_DIR") or "").strip()
    if box_override:
        box_dir = Path(box_override)
    elif os.environ.get("TEENY_BOX") == "promise-post" and os.environ.get("HOME"):
        box_dir = Path(os.environ["HOME"])
    else:
        box_dir = state_root / "box" / "tools" / "promise-post"

    work_override = (os.environ.get("PROMISE_POST_WORK_DIR") or "").strip()
    work_dir = Path(work_override) if work_override else (home_dir / "work")
    return box_dir, work_dir, Path(cli)


def default_state(ts: str) -> dict[str, Any]:
    return {
        "promise": PROMISE_ID,
        "state": "pending",
        "attempts": 0,
        "post_id": None,
        "last_answer": None,
        "updated_at": ts,
        "in_doubt_at": None,
    }


def load_state(path: Path, ts: str) -> dict[str, Any]:
    try:
        raw = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        return default_state(ts)
    except OSError as exc:
        raise StateFileError(f"cannot read {path}: {exc}") from None
    try:
        data = json.loads(raw)
    except ValueError as exc:
        raise StateFileError(f"corrupt state file {path}: {exc}") from None
    if not isinstance(data, dict):
        raise StateFileError(f"corrupt state file {path}: root must be object")
    state = data.get("state")
    attempts = data.get("attempts")
    post_id = data.get("post_id")
    last_answer = data.get("last_answer")
    if state not in STATES:
        raise StateFileError(f"corrupt state file {path}: invalid state {state!r}")
    if isinstance(attempts, bool) or not isinstance(attempts, int) or attempts < 0:
        raise StateFileError(f"corrupt state file {path}: invalid attempts {attempts!r}")
    if post_id is not None and (not isinstance(post_id, str) or not post_id.strip()):
        raise StateFileError(f"corrupt state file {path}: invalid post_id")
    if last_answer is not None and not isinstance(last_answer, str):
        raise StateFileError(f"corrupt state file {path}: invalid last_answer")
    return {
        "promise": PROMISE_ID,
        "state": state,
        "attempts": attempts,
        "post_id": post_id,
        "last_answer": last_answer,
        "updated_at": data.get("updated_at") if isinstance(data.get("updated_at"), str) else ts,
        "in_doubt_at": data.get("in_doubt_at") if isinstance(data.get("in_doubt_at"), str) else None,
    }


def atomic_write_json(path: Path, payload: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        fd, tmp_name = tempfile.mkstemp(dir=str(path.parent), prefix=f".{path.name}.")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(json.dumps(payload, sort_keys=True) + "\n")
            os.replace(tmp_name, path)
        except BaseException:
            try:
                os.unlink(tmp_name)
            except OSError:
                pass
            raise
    except OSError as exc:
        raise StateFileError(f"cannot write {path}: {exc}") from None


def report_payload(state_obj: dict[str, Any]) -> dict[str, Any]:
    return {
        "promise": PROMISE_ID,
        "state": state_obj["state"],
        "attempts": state_obj["attempts"],
        "post_id": state_obj["post_id"],
        "last_answer": state_obj["last_answer"],
        "updated_at": state_obj["updated_at"],
    }


def persist(state_path: Path, report_path: Path, state_obj: dict[str, Any]) -> dict[str, Any]:
    atomic_write_json(state_path, state_obj)
    rep = report_payload(state_obj)
    atomic_write_json(report_path, rep)
    return rep


def has_evidence(work_dir: Path) -> bool:
    audit_dir = work_dir / "eia-audit"
    if not audit_dir.is_dir() or audit_dir.is_symlink():
        return False
    try:
        for root, _, files in os.walk(audit_dir, followlinks=False):
            for name in files:
                candidate = Path(root) / name
                if candidate.is_file() and not candidate.is_symlink():
                    return True
    except OSError:
        return False
    return False


def _extract_landed_post_id(node: Any) -> str | None:
    """Recursively inspect pulse JSON for an X post entry matching FIXED_TEXT."""
    if isinstance(node, dict):
        surface = node.get("surface")
        kind = node.get("kind")
        if surface not in (None, "x", "x.post") or kind in ("reply", "x.reply"):
            pass
        else:
            text = node.get("text")
            if isinstance(text, str) and text.strip() == FIXED_TEXT:
                for key in ("id", "post_id"):
                    raw_id = node.get(key)
                    if not isinstance(raw_id, bool) and isinstance(raw_id, (str, int)) and str(raw_id).strip():
                        return str(raw_id).strip()
                ref = node.get("ref")
                if isinstance(ref, dict):
                    raw_id = ref.get("id")
                    if not isinstance(raw_id, bool) and isinstance(raw_id, (str, int)) and str(raw_id).strip():
                        return str(raw_id).strip()
        for key, child in node.items():
            if key in ("replies", "moltbook", "reddit"):
                continue
            found = _extract_landed_post_id(child)
            if found is not None:
                return found
    elif isinstance(node, list):
        for item in node:
            found = _extract_landed_post_id(item)
            if found is not None:
                return found
    return None


def read_pulse_for_post(cli: Path, timeout: float) -> tuple[bool, str | None, str | None]:
    """Return (ok, landed_post_id, error_reason)."""
    try:
        proc = subprocess.run([str(cli), "pulse"], capture_output=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        return False, None, f"pulse timed out after {timeout:g}s"
    except OSError as exc:
        return False, None, f"pulse failed to start: {exc}"
    if proc.returncode != 0:
        return False, None, f"pulse exited {proc.returncode}"
    try:
        payload = json.loads(proc.stdout.decode("utf-8"))
    except ValueError:
        return False, None, "pulse returned invalid JSON"
    if not isinstance(payload, dict) or payload.get("status") not in (None, "ok"):
        return False, None, "pulse refused or failed"
    return True, _extract_landed_post_id(payload), None


def extract_do_post_id(payload: dict[str, Any]) -> str | None:
    if payload.get("filed") == "studio_pitch" or payload.get("dry_run") is True:
        return None
    for key in ("post_id", "id"):
        val = payload.get(key)
        if not isinstance(val, bool) and isinstance(val, (str, int)) and str(val).strip():
            return str(val).strip()
    for nested_key in ("post", "out", "result"):
        nested = payload.get(nested_key)
        if isinstance(nested, dict):
            if nested.get("dry_run") is True:
                return None
            for key in ("post_id", "id"):
                val = nested.get(key)
                if not isinstance(val, bool) and isinstance(val, (str, int)) and str(val).strip():
                    return str(val).strip()
    return None


def short_reason(payload: Any, fallback: str) -> str:
    if isinstance(payload, dict):
        for key in ("reason", "refused", "error", "why", "rule", "note"):
            val = payload.get(key)
            if isinstance(val, str) and val.strip():
                return val.strip()[:160]
        held = payload.get("held")
        if isinstance(held, dict) and isinstance(held.get("rule"), str):
            return f"held:{held['rule']}"[:160]
        if payload.get("filed") == "studio_pitch":
            return "filed as studio_pitch instead of posting"
    return fallback[:160]


def main(argv: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    dry_run = False
    for arg in args:
        if arg in ("--dry-run", "dry-run"):
            dry_run = True
        else:
            print("usage: run.py [--dry-run]", file=sys.stderr)
            return 2

    now = now_utc()
    ts = fmt_iso(now)
    box_dir, work_dir, cli = resolve_paths()
    state_path = box_dir / "state.json"
    report_path = work_dir / "promise-post.json"
    lock_path = box_dir / "lock"
    timeout = float(os.environ.get("PROMISE_POST_TIMEOUT") or CALL_TIMEOUT_SECS)

    if dry_run:
        try:
            current = load_state(state_path, ts)
        except StateFileError as exc:
            print(json.dumps({"dry_run": True, "text": FIXED_TEXT, "decision": "state_error", "error": str(exc)}))
            return 1
        if current["state"] in TERMINAL_STATES:
            decision = f"noop_{current['state']}"
        elif not has_evidence(work_dir):
            decision = "missing_evidence"
        else:
            ok, landed_id, err = read_pulse_for_post(cli, timeout)
            if not ok:
                decision = f"pulse_unavailable:{err}"
            elif landed_id:
                decision = f"already_landed:{landed_id}"
            else:
                decision = "would_post"
        print(json.dumps({"dry_run": True, "promise": PROMISE_ID, "text": FIXED_TEXT, "decision": decision}))
        return 0

    try:
        box_dir.mkdir(parents=True, exist_ok=True)
        lock_fh = open(lock_path, "a+", encoding="utf-8")
    except OSError as exc:
        print(f"promise-post: cannot open lock {lock_path}: {exc}", file=sys.stderr)
        return 1

    try:
        try:
            fcntl.flock(lock_fh.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0

        try:
            state_obj = load_state(state_path, ts)
        except StateFileError as exc:
            print(f"promise-post: {exc}", file=sys.stderr)
            return 1

        if state_obj["state"] in TERMINAL_STATES:
            try:
                rep = persist(state_path, report_path, state_obj)
            except StateFileError as exc:
                print(f"promise-post: {exc}", file=sys.stderr)
                return 1
            print(json.dumps(rep, sort_keys=True))
            return 0

        if not has_evidence(work_dir):
            state_obj["last_answer"] = "eia-audit evidence folder missing or empty"
            state_obj["updated_at"] = ts
            try:
                rep = persist(state_path, report_path, state_obj)
            except StateFileError as exc:
                print(f"promise-post: {exc}", file=sys.stderr)
                return 1
            print(json.dumps(rep, sort_keys=True))
            return 3

        pulse_ok, landed_id, pulse_err = read_pulse_for_post(cli, timeout)
        if not pulse_ok:
            state_obj["last_answer"] = pulse_err or "pulse unavailable"
            state_obj["updated_at"] = ts
            try:
                rep = persist(state_path, report_path, state_obj)
            except StateFileError as exc:
                print(f"promise-post: {exc}", file=sys.stderr)
                return 1
            print(json.dumps(rep, sort_keys=True))
            return 5 if state_obj["state"] == "in_doubt" else 4

        if landed_id is not None:
            state_obj["state"] = "posted"
            state_obj["post_id"] = landed_id
            state_obj["last_answer"] = "found in pulse"
            state_obj["updated_at"] = ts
            try:
                rep = persist(state_path, report_path, state_obj)
            except StateFileError as exc:
                print(f"promise-post: {exc}", file=sys.stderr)
                return 1
            print(json.dumps(rep, sort_keys=True))
            return 0

        if state_obj["state"] == "in_doubt":
            sent_when = parse_iso(state_obj.get("in_doubt_at")) or parse_iso(state_obj.get("updated_at"))
            if sent_when is None or (now - sent_when).total_seconds() < IN_DOUBT_RETRY_SECS:
                state_obj["last_answer"] = "waiting 24h after in_doubt send before retry"
                state_obj["updated_at"] = ts
                try:
                    rep = persist(state_path, report_path, state_obj)
                except StateFileError as exc:
                    print(f"promise-post: {exc}", file=sys.stderr)
                    return 1
                print(json.dumps(rep, sort_keys=True))
                return 5
            if state_obj["attempts"] >= MAX_ATTEMPTS:
                state_obj["state"] = "given_up"
                state_obj["last_answer"] = "not in pulse after 24h and max attempts reached"
                state_obj["updated_at"] = ts
                try:
                    rep = persist(state_path, report_path, state_obj)
                except StateFileError as exc:
                    print(f"promise-post: {exc}", file=sys.stderr)
                    return 1
                print(json.dumps(rep, sort_keys=True))
                return 0
            state_obj["state"] = "retry"
            state_obj["in_doubt_at"] = None

        intent = json.dumps({"do": "post_x", "text": FIXED_TEXT})
        try:
            proc = subprocess.run([str(cli), "do", intent], capture_output=True, timeout=timeout)
        except subprocess.TimeoutExpired:
            state_obj["attempts"] += 1
            state_obj["state"] = "in_doubt"
            state_obj["in_doubt_at"] = ts
            state_obj["last_answer"] = f"do timed out after {timeout:g}s"
            state_obj["updated_at"] = ts
            try:
                rep = persist(state_path, report_path, state_obj)
            except StateFileError as exc:
                print(f"promise-post: {exc}", file=sys.stderr)
                return 1
            print(json.dumps(rep, sort_keys=True))
            return 5
        except OSError as exc:
            state_obj["attempts"] += 1
            state_obj["state"] = "given_up" if state_obj["attempts"] >= MAX_ATTEMPTS else "retry"
            state_obj["last_answer"] = f"do failed to start: {exc}"[:160]
            state_obj["updated_at"] = ts
            try:
                rep = persist(state_path, report_path, state_obj)
            except StateFileError as exc:
                print(f"promise-post: {exc}", file=sys.stderr)
                return 1
            print(json.dumps(rep, sort_keys=True))
            return 4

        try:
            answer = json.loads(proc.stdout.decode("utf-8"))
        except ValueError:
            answer = None

        if proc.returncode == 0 and isinstance(answer, dict) and answer.get("status") in (None, "ok"):
            if answer.get("held") or answer.get("filed") == "studio_pitch" or answer.get("refused"):
                state_obj["attempts"] += 1
                state_obj["state"] = "given_up" if state_obj["attempts"] >= MAX_ATTEMPTS else "retry"
                state_obj["last_answer"] = short_reason(answer, "post_x paused or refused")
                state_obj["updated_at"] = ts
                code = 4
            else:
                pid = extract_do_post_id(answer)
                state_obj["attempts"] += 1
                if pid is not None:
                    state_obj["state"] = "posted"
                    state_obj["post_id"] = pid
                    state_obj["last_answer"] = "posted"
                    state_obj["updated_at"] = ts
                    code = 0
                else:
                    state_obj["state"] = "in_doubt"
                    state_obj["in_doubt_at"] = ts
                    state_obj["last_answer"] = "ok answer lacked post id"
                    state_obj["updated_at"] = ts
                    code = 5
        else:
            state_obj["attempts"] += 1
            state_obj["state"] = "given_up" if state_obj["attempts"] >= MAX_ATTEMPTS else "retry"
            fallback = f"do exited {proc.returncode}"
            state_obj["last_answer"] = short_reason(answer, fallback)
            state_obj["updated_at"] = ts
            code = 4

        try:
            rep = persist(state_path, report_path, state_obj)
        except StateFileError as exc:
            print(f"promise-post: {exc}", file=sys.stderr)
            return 1
        print(json.dumps(rep, sort_keys=True))
        return code
    finally:
        lock_fh.close()


if __name__ == "__main__":
    sys.exit(main())
