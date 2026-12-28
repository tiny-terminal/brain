"""CLI and directory entrypoint (`python3 -m home` / `python3 home`) for home/tools/<name>/ packages."""
from __future__ import annotations

import ast
from collections.abc import Mapping, Sequence
import importlib.util
import inspect
import io
import itertools
import os
from pathlib import Path
import re
import select
import subprocess
import sys
import threading

DEFAULT_TOOLS_DIR = Path(__file__).resolve().parent / "tools"
TOOL_NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*\Z")
_ENTRIES = ("run.py", "run.sh", "run")
_MAX_ARGV = 256
_MAX_ARG_LEN = 16_384


class _StdoutBoundaryError(Exception):
    """Raised when writing or flushing sys.stdout fails while running a tool."""


class _BoundaryBinaryStream:
    def __init__(self, stream: object) -> None:
        self._stream = stream

    def write(self, data: object) -> int:
        try:
            return self._stream.write(data)  # type: ignore[attr-defined]
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise _StdoutBoundaryError from exc

    def writelines(self, lines: object) -> None:
        try:
            self._stream.writelines(lines)  # type: ignore[attr-defined]
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise _StdoutBoundaryError from exc

    def flush(self) -> None:
        try:
            self._stream.flush()  # type: ignore[attr-defined]
        except (BrokenPipeError, OSError, ValueError) as exc:
            raise _StdoutBoundaryError from exc

    @property
    def raw(self) -> object:
        return _BoundaryBinaryStream(getattr(self._stream, "raw"))

    def __getattr__(self, name: str) -> object:
        return getattr(self._stream, name)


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

    @property
    def buffer(self) -> object:
        return _BoundaryBinaryStream(getattr(self._stream, "buffer"))

    def __getattr__(self, name: str) -> object:
        return getattr(self._stream, name)


def _is_closed(stream: object) -> bool:
    try:
        return bool(getattr(stream, "closed", False))
    except ValueError:
        return True


def _emit_stderr(message: object) -> None:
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


def _stdout_fd_broken(stream: object) -> bool:
    if stream is None or _is_closed(stream):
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


def _discard_failed_cli_stdout(stream: object) -> None:
    try:
        fd = stream.fileno()  # type: ignore[attr-defined]
    except (AttributeError, OSError, ValueError):
        return
    if not isinstance(fd, int) or isinstance(fd, bool) or fd < 0:
        return
    r1 = -1
    w1 = -1
    r2 = -1
    w2 = -1
    reader: threading.Thread | None = None
    try:
        r1, w1 = os.pipe()
        os.dup2(w1, fd)
        os.close(w1)
        w1 = -1

        def _drain(read_fd: int) -> None:
            try:
                while os.read(read_fd, 65_536):
                    pass
            except OSError:
                pass

        reader = threading.Thread(target=_drain, args=(r1,), daemon=True)
        reader.start()
        try:
            stream.flush()  # type: ignore[attr-defined]
        except (AttributeError, OSError, UnicodeEncodeError, ValueError):
            pass
        r2, w2 = os.pipe()
        os.dup2(w2, fd)
        os.close(w2)
        w2 = -1
        reader.join(timeout=0.5)
    except OSError:
        pass
    finally:
        for extra_fd in (w1, w2, r1, r2):
            if extra_fd >= 0 and extra_fd != fd:
                try:
                    os.close(extra_fd)
                except OSError:
                    pass


def _resolve_root(root: Path | str | None) -> Path:
    base = DEFAULT_TOOLS_DIR if root is None else Path(root)
    if base.is_symlink():
        raise LookupError(f"refusing symlinked tools root: {base}")
    resolved = base.resolve()
    if not resolved.is_dir():
        raise LookupError(f"tools directory does not exist: {base}")
    return resolved


def _resolve_tool_entry(name: str, tools_root: Path) -> Path:
    if not isinstance(name, str) or not TOOL_NAME_RE.fullmatch(name):
        raise ValueError(f"invalid tool name: {name!r}")
    folder = tools_root / name
    if folder.is_symlink() or not folder.is_dir():
        raise LookupError(f"unknown or symlinked tool: {name}")
    folder_real = folder.resolve()
    try:
        folder_real.relative_to(tools_root)
    except ValueError as exc:
        raise LookupError(f"tool directory escapes tools root: {name}") from exc
    for entry_name in _ENTRIES:
        candidate = folder / entry_name
        if candidate.is_symlink() or not candidate.is_file():
            continue
        candidate_real = candidate.resolve()
        try:
            candidate_real.relative_to(folder_real)
        except ValueError:
            continue
        return candidate_real
    raise LookupError(f"tool has no valid entrypoint: {name}")


def _list_valid_tools(tools_root: Path) -> tuple[str, ...]:
    found: list[str] = []
    for child in sorted(tools_root.iterdir(), key=lambda p: p.name):
        if child.is_symlink() or not child.is_dir() or not TOOL_NAME_RE.fullmatch(child.name):
            continue
        try:
            _resolve_tool_entry(child.name, tools_root)
        except (LookupError, ValueError):
            continue
        found.append(child.name)
    return tuple(found)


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


def _normalize_exit(raw_code: object) -> int:
    if raw_code is None:
        return 0
    if isinstance(raw_code, bool):
        return 1 if raw_code else 0
    if isinstance(raw_code, int):
        return int(raw_code)
    _emit_stderr(raw_code)
    return 1


def _is_main_guard_test(node: ast.AST) -> bool:
    if (
        not isinstance(node, ast.Compare)
        or len(node.ops) != 1
        or not isinstance(node.ops[0], ast.Eq)
        or len(node.comparators) != 1
    ):
        return False
    left, right = node.left, node.comparators[0]
    return (
        isinstance(left, ast.Name)
        and left.id == "__name__"
        and isinstance(right, ast.Constant)
        and right.value == "__main__"
    ) or (
        isinstance(right, ast.Name)
        and right.id == "__name__"
        and isinstance(left, ast.Constant)
        and left.value == "__main__"
    )


def _has_main_guard(entry: Path) -> bool:
    try:
        tree = ast.parse(entry.read_bytes(), filename=str(entry))
    except (OSError, SyntaxError, ValueError):
        return False

    def _scan_body(stmts: list[ast.stmt]) -> bool:
        for stmt in stmts:
            if isinstance(stmt, ast.If):
                if _is_main_guard_test(stmt.test):
                    return True
                if _scan_body(stmt.body) or _scan_body(stmt.orelse):
                    return True
            elif isinstance(stmt, ast.With):
                if _scan_body(stmt.body):
                    return True
            elif isinstance(stmt, ast.Try):
                if (
                    _scan_body(stmt.body)
                    or any(_scan_body(h.body) for h in stmt.handlers)
                    or _scan_body(stmt.orelse)
                    or _scan_body(stmt.finalbody)
                ):
                    return True
        return False

    return _scan_body(tree.body)


def _path_within(candidate: str | Path, directory: Path) -> bool:
    try:
        Path(candidate).resolve().relative_to(directory)
        return True
    except (OSError, RuntimeError, ValueError):
        return False


def _is_tool_module(module: object, tool_dir: Path) -> bool:
    if module is None:
        return True
    mod_file = getattr(module, "__file__", None)
    if isinstance(mod_file, str) and _path_within(mod_file, tool_dir):
        return True
    mod_paths = getattr(module, "__path__", None)
    if mod_paths is not None:
        try:
            for item in mod_paths:
                if isinstance(item, str) and _path_within(item, tool_dir):
                    return True
        except TypeError:
            pass
    if mod_file is None and mod_paths is None:
        return True
    return False


def _local_import_names(tool_dir: Path, entry_name: str) -> set[str]:
    stdlib_names = set(getattr(sys, "stdlib_module_names", ())) | set(sys.builtin_module_names)
    names: set[str] = set()
    try:
        children = list(tool_dir.iterdir())
    except OSError:
        return names
    for child in children:
        if child.name == entry_name or child.name.startswith("."):
            continue
        if child.is_file() and child.suffix == ".py" and child.stem.isidentifier():
            if child.stem not in stdlib_names:
                names.add(child.stem)
        elif child.is_dir() and child.name.isidentifier():
            if child.name not in stdlib_names:
                names.add(child.name)
    return names


def _execute_tool(entry: Path, tool_args: list[str], env_snap: dict[str, str] | None) -> int:
    if entry.name == "run.py":
        tool_dir = entry.parent.resolve()
        has_guard = _has_main_guard(entry)
        mod_name = "__main__" if has_guard else f"_teeny_home_tool_{entry.parent.name.replace('-', '_')}"
        saved_argv = list(sys.argv)
        saved_path = list(sys.path)
        saved_env = dict(os.environ)
        saved_modules = dict(sys.modules)
        local_names = _local_import_names(tool_dir, entry.name)
        try:
            for existing_key in list(sys.modules):
                top_name = existing_key.split(".", 1)[0]
                if top_name in local_names:
                    sys.modules.pop(existing_key, None)
            if env_snap is not None:
                os.environ.clear()
                os.environ.update(env_snap)
            sys.argv = [str(entry), *tool_args]
            sys.path.insert(0, str(tool_dir))
            spec = importlib.util.spec_from_file_location(mod_name, entry)
            if spec is None or spec.loader is None:
                return 1
            module = importlib.util.module_from_spec(spec)
            sys.modules[mod_name] = module
            spec.loader.exec_module(module)
            if has_guard:
                return 0
            fn = getattr(module, "main", None)
            if callable(fn):
                sig = inspect.signature(fn)
                params = list(sig.parameters.values())
                accepts_args = any(
                    p.kind
                    in (
                        inspect.Parameter.POSITIONAL_ONLY,
                        inspect.Parameter.POSITIONAL_OR_KEYWORD,
                        inspect.Parameter.VAR_POSITIONAL,
                    )
                    for p in params
                )
                ret = fn(list(tool_args)) if accepts_args else fn()
                return _normalize_exit(ret)
            return 0
        finally:
            sys.argv = saved_argv
            sys.path[:] = saved_path
            os.environ.clear()
            os.environ.update(saved_env)
            for mod_key, mod_obj in list(sys.modules.items()):
                if mod_key in saved_modules:
                    sys.modules[mod_key] = saved_modules[mod_key]
                elif mod_key == mod_name or _is_tool_module(mod_obj, tool_dir):
                    sys.modules.pop(mod_key, None)
            for mod_key, prev_mod in saved_modules.items():
                if mod_key not in sys.modules:
                    sys.modules[mod_key] = prev_mod

    cmd = ["bash", str(entry), *tool_args] if entry.name == "run.sh" else [str(entry), *tool_args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, env=env_snap, check=False)
    except (OSError, UnicodeDecodeError) as exc:
        _emit_stderr(exc)
        return 1
    if proc.stdout:
        sys.stdout.write(proc.stdout)
    if proc.stderr:
        _emit_stderr(proc.stderr.rstrip("\n"))
    if proc.returncode < 0:
        return 128 + (-proc.returncode)
    return proc.returncode


def _run_impl(
    argv: Sequence[str] | None = None,
    *,
    root: Path | str | None = None,
    env: Mapping[str, str] | None = None,
) -> tuple[int, bool]:
    try:
        out = sys.stdout
        if _stdout_fd_broken(out):
            return 1, True

        if argv is None:
            raw_iter: Sequence[str] = sys.argv[1:]
        elif isinstance(argv, (str, bytes, bytearray, memoryview, range)) or not isinstance(argv, Sequence):
            return 1, False
        else:
            raw_iter = argv

        args: list[str] = []
        for item in itertools.islice(raw_iter, _MAX_ARGV + 1):
            if not isinstance(item, str) or "\x00" in item or len(item) > _MAX_ARG_LEN:
                return 1, False
            args.append(item)
        if len(args) > _MAX_ARGV:
            return 1, False

        try:
            env_snap = _snapshot_env(env)
        except ValueError:
            return 1, False

        try:
            tools_root = _resolve_root(root)
        except LookupError as exc:
            _emit_stderr(exc)
            return 2, False

        boundary = _BoundaryStdout(out)
        try:
            sys.stdout = boundary  # type: ignore[assignment]
            if not args or args[0] in ("--list", "list"):
                if len(args) > 1:
                    _emit_stderr("usage: python3 -m home [--list | --check <tool> | [run] <tool> [args...]]")
                    return 2, False
                for tool_name in _list_valid_tools(tools_root):
                    sys.stdout.write(f"{tool_name}\n")
                code = 0
            elif args[0] in ("--check", "check"):
                if len(args) != 2:
                    _emit_stderr("usage: python3 -m home --check <tool>")
                    return 2, False
                try:
                    entry = _resolve_tool_entry(args[1], tools_root)
                except (LookupError, ValueError) as exc:
                    _emit_stderr(exc)
                    return 2, False
                sys.stdout.write(f"{entry}\n")
                code = 0
            elif args[0] in ("-h", "--help"):
                sys.stdout.write("usage: python3 -m home [--list | --check <tool> | [run] <tool> [args...]]\n")
                code = 0
            else:
                if args[0] == "run":
                    if len(args) < 2:
                        _emit_stderr("usage: python3 -m home run <tool> [args...]")
                        return 2, False
                    target_name = args[1]
                    tool_args = args[2:]
                else:
                    target_name = args[0]
                    tool_args = args[1:]
                try:
                    entry = _resolve_tool_entry(target_name, tools_root)
                except (LookupError, ValueError) as exc:
                    _emit_stderr(exc)
                    return 2, False
                code = _execute_tool(entry, tool_args, env_snap)
        except SystemExit as exc:
            code = _normalize_exit(exc.code)
        except _StdoutBoundaryError:
            return 1, True
        finally:
            sys.stdout = out

        if _is_closed(out):
            return 1, True
        try:
            out.flush()
        except (BrokenPipeError, OSError, UnicodeEncodeError, ValueError):
            return 1, True
        if _stdout_fd_broken(out):
            return 1, True
        return code, False
    except KeyboardInterrupt:
        return 130, False


def run(
    argv: Sequence[str] | None = None,
    *,
    root: Path | str | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    """Execute the `home` CLI over shipped `home/tools/<name>/` packages safely."""
    code, _ = _run_impl(argv, root=root, env=env)
    return code


def _cli_main() -> int:
    out = sys.stdout
    code, stdout_failed = _run_impl()
    if stdout_failed:
        _discard_failed_cli_stdout(out)
    return code


if __name__ == "__main__":
    sys.exit(_cli_main())
