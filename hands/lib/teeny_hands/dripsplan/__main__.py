"""Entry point for `python -m teeny_hands.dripsplan`."""
from __future__ import annotations

from collections.abc import Sequence
import io
import os
import select
import sys
from typing import Any
import unicodedata

from . import cli

_MAX_ARGV_LEN = 16
_USAGE = "usage: dripsplan validate <config.yaml|json> | dripsplan emit <config.yaml|json>"


class _NullStderr:
    closed = False

    def write(self, _text: str) -> int:
        return 0

    def flush(self) -> None:
        return None


class _MissingStdout:
    closed = True

    def write(self, _text: str) -> int:
        raise OSError("stdout is unavailable")

    def flush(self) -> None:
        raise OSError("stdout is unavailable")


def _is_closed(stream: Any) -> bool:
    try:
        return bool(getattr(stream, "closed", False))
    except ValueError:
        return True


def _valid_arg(item: Any) -> bool:
    if not isinstance(item, str):
        return False
    if "\x00" in item or any(0xD800 <= ord(ch) <= 0xDFFF for ch in item):
        return False
    if any(unicodedata.category(ch) == "Cf" for ch in item):
        if not any(not ch.isspace() and unicodedata.category(ch) != "Cf" for ch in item):
            return False
    return True


def _stdout_fd_broken(stream: Any) -> bool:
    try:
        fd = stream.fileno()
    except (AttributeError, io.UnsupportedOperation):
        return False
    except (OSError, ValueError):
        return True
    if not isinstance(fd, int) or isinstance(fd, bool) or fd < 0:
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


def _silence_broken_stdout(stream: Any) -> None:
    try:
        fd = stream.fileno()
    except (AttributeError, OSError, ValueError):
        return
    if not isinstance(fd, int) or isinstance(fd, bool) or fd < 0 or not _stdout_fd_broken(stream):
        return
    devnull = -1
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        os.dup2(devnull, fd)
    except OSError:
        pass
    finally:
        if devnull >= 0 and devnull != fd:
            try:
                os.close(devnull)
            except OSError:
                pass


def _safe_stderr(message: object) -> None:
    err = sys.stderr
    if err is None:
        return
    try:
        if getattr(err, "closed", False):
            return
        err.write(f"{message}\n")
        err.flush()
    except (AttributeError, OSError, UnicodeEncodeError, ValueError):
        pass


def _normalize_exit(raw_code: object) -> int:
    if raw_code is None:
        return 0
    if isinstance(raw_code, bool):
        return 1 if raw_code else 0
    if isinstance(raw_code, int):
        return int(raw_code)
    _safe_stderr(raw_code)
    return 1


def run(argv: Sequence[str] | None = None) -> int:
    """Run the dripsplan CLI with bounded argv validation and safe stdio guards."""
    raw_args: Any = sys.argv[1:] if argv is None else argv
    if (
        not isinstance(raw_args, Sequence)
        or isinstance(raw_args, (str, bytes, bytearray, memoryview, range))
        or len(raw_args) > _MAX_ARGV_LEN
        or not all(_valid_arg(item) for item in raw_args)
    ):
        _safe_stderr(_USAGE)
        return 2

    orig_out = sys.stdout
    orig_err = sys.stderr
    replace_out = orig_out is None
    replace_err = orig_err is None or _is_closed(orig_err)
    try:
        if not replace_out and _stdout_fd_broken(orig_out):
            _silence_broken_stdout(orig_out)
            return 1
        if not replace_out and _is_closed(orig_out):
            return 1
        if replace_out:
            sys.stdout = _MissingStdout()  # type: ignore[assignment]
        if replace_err:
            sys.stderr = _NullStderr()  # type: ignore[assignment]
        try:
            code = _normalize_exit(cli.main(list(raw_args)))
        except SystemExit as exc:
            code = _normalize_exit(exc.code)
        if orig_out is None or _is_closed(orig_out):
            return 1
        orig_out.flush()
        if _stdout_fd_broken(orig_out):
            _silence_broken_stdout(orig_out)
            return 1
        return code
    except KeyboardInterrupt:
        return 130
    except (BrokenPipeError, OSError, ValueError):
        _silence_broken_stdout(orig_out)
        return 1
    except UnicodeEncodeError:
        return 1
    finally:
        sys.stdout = orig_out
        sys.stderr = orig_err


if __name__ == "__main__":
    raise SystemExit(run())
