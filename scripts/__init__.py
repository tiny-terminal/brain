"""Validated package registry and isolated runner for diagnostic tools under scripts/<name>/."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import importlib.util
import inspect
import io
import itertools
import os
from pathlib import Path
import re
import select
import sys
from types import ModuleType

SCRIPTS_DIR = Path(__file__).resolve().parent
SCRIPT_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_CANDIDATE_FILES = ("lf.py", "run.py", "main.py")
_MAX_ARGV = 256
_MAX_ARG_LEN = 16_384

__all__ = [
    "SCRIPTS_DIR",
    "SCRIPT_NAME_RE",
    "list_scripts",
    "load_script",
    "resolve_script",
    "run_script",
]


class _StdoutBoundaryError(Exception):
    """Raised when writing or flushing sys.stdout fails while running a script."""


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


def _emit_stderr(message: object) -> None:
    err = sys.stderr
    if err is None or getattr(err, "closed", False):
        return
    try:
        err.write(f"{message}\n")
        err.flush()
    except (AttributeError, OSError, ValueError):
        pass


def _stdout_fd_broken(stream: object) -> bool:
    if stream is None or getattr(stream, "closed", False):
        return True
    try:
        fd = stream.fileno()  # type: ignore[attr-defined]
    except (AttributeError, io.UnsupportedOperation):
        return not callable(getattr(stream, "write", None))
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


def _resolve_root(root: Path | str | None) -> Path:
    base = SCRIPTS_DIR if root is None else Path(root)
    if base.is_symlink():
        raise LookupError(f"refusing symlinked scripts root: {base}")
    resolved = base.resolve()
    if not resolved.is_dir():
        raise LookupError(f"scripts root is not a directory: {base}")
    return resolved


def resolve_script(name: str, *, root: Path | str | None = None) -> Path:
    """Resolve a validated `scripts/<name>/` Python entrypoint inside `root`."""
    if not isinstance(name, str) or not SCRIPT_NAME_RE.fullmatch(name):
        raise ValueError(f"invalid script name: {name!r}")
    root_real = _resolve_root(root)
    folder = root_real / name
    if folder.is_symlink() or not folder.is_dir():
        raise LookupError(f"unknown or symlinked script package: {name}")
    folder_real = folder.resolve()
    try:
        folder_real.relative_to(root_real)
    except ValueError as exc:
        raise LookupError(f"script directory escapes root: {name}") from exc

    stem_py = f"{name.replace('-', '_')}.py"
    candidates = (*_CANDIDATE_FILES, stem_py) if stem_py not in _CANDIDATE_FILES else _CANDIDATE_FILES
    for filename in candidates:
        candidate = folder / filename
        if candidate.is_symlink() or not candidate.is_file():
            continue
        candidate_real = candidate.resolve()
        try:
            candidate_real.relative_to(folder_real)
        except ValueError:
            continue
        return candidate_real
    raise LookupError(f"script package has no valid Python entrypoint: {name}")


def list_scripts(*, root: Path | str | None = None) -> tuple[str, ...]:
    """List valid, symlink-contained script packages under `root`."""
    root_real = _resolve_root(root)
    names: list[str] = []
    for child in sorted(root_real.iterdir(), key=lambda p: p.name):
        if child.is_symlink() or not child.is_dir() or not SCRIPT_NAME_RE.fullmatch(child.name):
            continue
        try:
            resolve_script(child.name, root=root_real)
        except (LookupError, ValueError):
            continue
        names.append(child.name)
    return tuple(names)


def load_script(name: str, *, root: Path | str | None = None) -> ModuleType:
    """Import a validated `scripts/<name>/` entrypoint with sys.path and sys.modules restored."""
    entry = resolve_script(name, root=root)
    mod_name = f"_teeny_script_{name.replace('-', '_')}"
    saved_path = list(sys.path)
    had_mod = mod_name in sys.modules
    prev_mod = sys.modules.get(mod_name)
    try:
        sys.path.insert(0, str(entry.parent))
        spec = importlib.util.spec_from_file_location(mod_name, entry)
        if spec is None or spec.loader is None:
            raise ImportError(f"unable to create module spec for {entry}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path[:] = saved_path
        if had_mod:
            sys.modules[mod_name] = prev_mod  # type: ignore[assignment]
        else:
            sys.modules.pop(mod_name, None)


def _snapshot_env(env: Mapping[str, str] | None) -> dict[str, str] | None:
    if env is None:
        return None
    if not isinstance(env, Mapping):
        raise ValueError("env must be a string mapping")
    snap: dict[str, str] = {}
    for k, v in dict(env).items():
        if not isinstance(k, str) or not isinstance(v, str) or not k or "=" in k or "\x00" in k or "\x00" in v:
            raise ValueError("invalid environment variable")
        snap[k] = v
    return snap


def run_script(
    name: str,
    argv: Sequence[str] = (),
    *,
    env: Mapping[str, str] | None = None,
    root: Path | str | None = None,
) -> int:
    """Run a validated `scripts/<name>/` entrypoint with isolated env, argv, and stdout guards."""
    try:
        out = sys.stdout
        if _stdout_fd_broken(out):
            return 1

        if isinstance(argv, (str, bytes, bytearray, memoryview, range)) or not isinstance(argv, Sequence):
            return 1
        args: list[str] = []
        for item in itertools.islice(argv, _MAX_ARGV + 1):
            if not isinstance(item, str) or "\x00" in item or len(item) > _MAX_ARG_LEN:
                return 1
            args.append(item)
        if len(args) > _MAX_ARGV:
            return 1

        try:
            env_snap = _snapshot_env(env)
        except ValueError:
            return 1

        try:
            entry = resolve_script(name, root=root)
        except (LookupError, ValueError) as exc:
            _emit_stderr(exc)
            return 2

        saved_argv = list(sys.argv)
        saved_env = dict(os.environ)
        boundary = _BoundaryStdout(out)
        sys.stdout = boundary  # type: ignore[assignment]
        try:
            if env_snap is not None:
                os.environ.clear()
                os.environ.update(env_snap)
            sys.argv = [str(entry), *args]
            module = load_script(name, root=root)
            fn = getattr(module, "main", None)
            if callable(fn):
                sig = inspect.signature(fn)
                accepts_args = any(
                    p.kind in (inspect.Parameter.POSITIONAL_ONLY, inspect.Parameter.POSITIONAL_OR_KEYWORD, inspect.Parameter.VAR_POSITIONAL)
                    for p in sig.parameters.values()
                )
                ret = fn(list(args)) if accepts_args else fn()
                if isinstance(ret, bool):
                    code = 1 if ret else 0
                else:
                    code = int(ret) if isinstance(ret, int) else 0
            else:
                code = 0
        except SystemExit as exc:
            raw_code = exc.code
            if raw_code is None:
                code = 0
            elif isinstance(raw_code, bool):
                code = 1 if raw_code else 0
            elif isinstance(raw_code, int):
                code = int(raw_code)
            else:
                _emit_stderr(raw_code)
                code = 1
        except _StdoutBoundaryError:
            return 1
        finally:
            if sys.stdout is boundary:
                sys.stdout = out
            sys.argv = saved_argv
            if env_snap is not None:
                os.environ.clear()
                os.environ.update(saved_env)

        if getattr(out, "closed", False):
            return 1
        try:
            out.flush()
        except (BrokenPipeError, OSError, UnicodeEncodeError, ValueError):
            return 1
        if _stdout_fd_broken(out):
            return 1
        return code
    except KeyboardInterrupt:
        return 130
