"""Package facade and sibling-import-isolated runner for brain/skills/own-model/embryo modules."""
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

SKILL_DIR = Path(__file__).resolve().parent
EMBRYO_DIR = SKILL_DIR / "embryo"
MODULE_NAME_RE = re.compile(r"^[a-z][a-z0-9_]*\Z")
_KNOWN_SIBLINGS = ("clean", "make_release", "sample", "story", "train")
_MAX_ARGV = 256
_MAX_ARG_LEN = 16_384

__all__ = [
    "EMBRYO_DIR",
    "MODULE_NAME_RE",
    "SKILL_DIR",
    "list_embryo_modules",
    "load_embryo_module",
    "resolve_embryo_module",
    "run_embryo_module",
]


class _StdoutBoundaryError(Exception):
    """Raised when writing or flushing sys.stdout fails while running an embryo module."""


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


def _resolve_embryo_root(root: Path | str | None) -> Path:
    base = EMBRYO_DIR if root is None else Path(root)
    if base.is_symlink():
        raise LookupError(f"refusing symlinked embryo root: {base}")
    resolved = base.resolve()
    if not resolved.is_dir():
        raise LookupError(f"embryo directory does not exist: {base}")
    return resolved


def resolve_embryo_module(name: str, *, root: Path | str | None = None) -> Path:
    """Resolve a public `embryo/<name>.py` module path with symlink containment."""
    if not isinstance(name, str) or not MODULE_NAME_RE.fullmatch(name):
        raise ValueError(f"invalid embryo module name: {name!r}")
    root_real = _resolve_embryo_root(root)
    candidate = root_real / f"{name}.py"
    if candidate.is_symlink() or not candidate.is_file():
        raise LookupError(f"unknown or symlinked embryo module: {name}")
    candidate_real = candidate.resolve()
    try:
        candidate_real.relative_to(root_real)
    except ValueError as exc:
        raise LookupError(f"embryo module escapes root: {name}") from exc
    return candidate_real


def list_embryo_modules(*, root: Path | str | None = None) -> tuple[str, ...]:
    """List valid public Python module names under `embryo/`."""
    root_real = _resolve_embryo_root(root)
    found: list[str] = []
    for child in sorted(root_real.iterdir(), key=lambda p: p.name):
        if child.is_symlink() or not child.is_file() or child.suffix != ".py":
            continue
        stem = child.stem
        if not MODULE_NAME_RE.fullmatch(stem):
            continue
        try:
            resolve_embryo_module(stem, root=root_real)
        except (LookupError, ValueError):
            continue
        found.append(stem)
    return tuple(found)


def _sibling_names(root_real: Path) -> set[str]:
    names = set(_KNOWN_SIBLINGS)
    for child in root_real.iterdir():
        if child.suffix == ".py" and MODULE_NAME_RE.fullmatch(child.stem):
            names.add(child.stem)
    return names


def load_embryo_module(name: str, *, root: Path | str | None = None) -> ModuleType:
    """Load an `embryo/<name>.py` module while isolating and restoring sibling `sys.modules` entries."""
    root_real = _resolve_embryo_root(root)
    entry = resolve_embryo_module(name, root=root_real)
    mod_name = f"_teeny_own_model_embryo_{name}"
    siblings = _sibling_names(root_real) | {mod_name}

    saved_path = list(sys.path)
    saved_modules: dict[str, tuple[bool, object]] = {
        key: (key in sys.modules, sys.modules.get(key)) for key in siblings
    }
    try:
        for key in siblings:
            sys.modules.pop(key, None)
        sys.path.insert(0, str(root_real))
        spec = importlib.util.spec_from_file_location(mod_name, entry)
        if spec is None or spec.loader is None:
            raise ImportError(f"cannot load spec for {entry}")
        module = importlib.util.module_from_spec(spec)
        sys.modules[mod_name] = module
        spec.loader.exec_module(module)
        return module
    finally:
        sys.path[:] = saved_path
        for key, (had_key, prev_val) in saved_modules.items():
            if had_key:
                sys.modules[key] = prev_val  # type: ignore[assignment]
            else:
                sys.modules.pop(key, None)


def _snapshot_env(env: Mapping[str, str] | None) -> dict[str, str] | None:
    if env is None:
        return None
    if not isinstance(env, Mapping):
        raise ValueError("env must be a string mapping")
    snap: dict[str, str] = {}
    for k, v in dict(env).items():
        if not isinstance(k, str) or not isinstance(v, str) or not k or "=" in k or "\x00" in k or "\x00" in v:
            raise ValueError("invalid environment entry")
        snap[k] = v
    return snap


def run_embryo_module(
    name: str,
    argv: Sequence[str] = (),
    *,
    env: Mapping[str, str] | None = None,
    root: Path | str | None = None,
) -> int:
    """Execute an `embryo/<name>.py` entrypoint with isolated sibling modules, env, argv, and stdout guards."""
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
            root_real = _resolve_embryo_root(root)
            entry = resolve_embryo_module(name, root=root_real)
        except (LookupError, ValueError) as exc:
            _emit_stderr(exc)
            return 2

        siblings = _sibling_names(root_real)
        saved_modules: dict[str, tuple[bool, object]] = {
            key: (key in sys.modules, sys.modules.get(key)) for key in siblings
        }
        saved_path = list(sys.path)
        saved_argv = list(sys.argv)
        saved_env = dict(os.environ)
        boundary = _BoundaryStdout(out)
        sys.stdout = boundary  # type: ignore[assignment]
        try:
            if env_snap is not None:
                os.environ.clear()
                os.environ.update(env_snap)
            for key in siblings:
                sys.modules.pop(key, None)
            sys.path.insert(0, str(root_real))
            sys.argv = [str(entry), *args]
            mod_name = f"_teeny_own_model_embryo_run_{name}"
            spec = importlib.util.spec_from_file_location(mod_name, entry)
            if spec is None or spec.loader is None:
                return 1
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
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
            sys.path[:] = saved_path
            for key, (had_key, prev_val) in saved_modules.items():
                if had_key:
                    sys.modules[key] = prev_val  # type: ignore[assignment]
                else:
                    sys.modules.pop(key, None)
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
