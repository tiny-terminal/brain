"""Package facade for home/tools/check-offer with closed-fd1 and stdout-boundary guards."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import errno
import importlib.util
import io
import itertools
import os
from pathlib import Path
import select
import sys
from types import ModuleType

_RUN_PATH = Path(__file__).resolve().with_name("run.py")
_MAX_ARGV = 256
_MAX_ARG_LEN = 16_384
_STDOUT_WRITE_ERRNOS = frozenset(
    getattr(errno, name)
    for name in ("EBADF", "EPIPE", "EIO", "ENOSPC", "EDQUOT", "EFBIG", "EINVAL", "ECONNRESET")
    if hasattr(errno, name)
)


class _StdoutBoundaryError(Exception):
    """Raised when writing or flushing sys.stdout fails inside check-offer."""


class _BoundaryStdout:
    def __init__(self, stream: object) -> None:
        self._stream = stream

    def write(self, data: str) -> int:
        try:
            return self._stream.write(data)  # type: ignore[attr-defined]
        except (BrokenPipeError, OSError, UnicodeEncodeError, ValueError) as exc:
            raise _StdoutBoundaryError from exc

    def writelines(self, lines: object) -> None:
        try:
            self._stream.writelines(lines)  # type: ignore[attr-defined]
        except (BrokenPipeError, OSError, UnicodeEncodeError, ValueError) as exc:
            raise _StdoutBoundaryError from exc

    def flush(self) -> None:
        try:
            self._stream.flush()  # type: ignore[attr-defined]
        except (BrokenPipeError, OSError, UnicodeEncodeError, ValueError) as exc:
            raise _StdoutBoundaryError from exc

    def __getattr__(self, name: str) -> object:
        return getattr(self._stream, name)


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


def load_run_module() -> ModuleType:
    """Load home/tools/check-offer/run.py as an isolated module instance."""
    spec = importlib.util.spec_from_file_location("teeny_home_tools_check_offer_run", _RUN_PATH)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {_RUN_PATH}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


_BASE_MODULE = load_run_module()
REQUIRED_SECTIONS = _BASE_MODULE.REQUIRED_SECTIONS
check_offer = _BASE_MODULE.check_offer


def run(argv: Sequence[str] | None = None, env: Mapping[str, str] | None = None) -> int:
    """Execute home/tools/check-offer/run.py safely with closed-fd1, env-isolation, and stdout-boundary guards."""
    try:
        out = sys.stdout
        if _stdout_fd_broken(out):
            return 1
        raw_argv = sys.argv[1:] if argv is None else argv
        if isinstance(raw_argv, (str, bytes, bytearray, memoryview, range)) or not isinstance(raw_argv, Sequence):
            return 1
        args = list(itertools.islice(iter(raw_argv), _MAX_ARGV + 1))
        if len(args) > _MAX_ARGV or not all(
            isinstance(arg, str) and len(arg) <= _MAX_ARG_LEN and "\x00" not in arg for arg in args
        ):
            return 1
        if env is not None:
            if not isinstance(env, Mapping) or not all(
                isinstance(k, str) and k != "" and "=" not in k and isinstance(v, str)
                and "\x00" not in k and "\x00" not in v
                for k, v in env.items()
            ):
                return 1
        module = load_run_module()
        proxy = _BoundaryStdout(out)
        wrapped = sys.stdout is out
        saved_env = os.environ.copy() if env is not None else None
        if wrapped:
            sys.stdout = proxy  # type: ignore[assignment]
        try:
            if env is not None:
                requested_env = dict(env)
                os.environ.clear()
                os.environ.update(requested_env)
            code = int(module.main(args))
        except _StdoutBoundaryError:
            return 1
        except SystemExit as exc:
            if exc.code is None:
                code = 0
            elif isinstance(exc.code, bool):
                code = int(exc.code)
            elif isinstance(exc.code, int):
                code = exc.code
            else:
                if sys.stderr is not None and not getattr(sys.stderr, "closed", False):
                    try:
                        print(exc.code, file=sys.stderr)
                    except (BrokenPipeError, OSError, UnicodeEncodeError, ValueError):
                        pass
                code = 1
        finally:
            if saved_env is not None:
                os.environ.clear()
                os.environ.update(saved_env)
            if wrapped and sys.stdout is proxy:
                sys.stdout = out  # type: ignore[assignment]
        if getattr(out, "closed", False):
            return 1
        try:
            out.flush()
        except (BrokenPipeError, OSError, UnicodeEncodeError, ValueError):
            return 1
        return code
    except KeyboardInterrupt:
        return 130


main = run

__all__ = [
    "REQUIRED_SECTIONS",
    "check_offer",
    "load_run_module",
    "main",
    "run",
]
