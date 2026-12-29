"""Directory and package entrypoint for `python3 home/tools/hello` and `python3 -m hello`."""
from __future__ import annotations

from collections.abc import Mapping, Sequence
import importlib.util
import os
from pathlib import Path
import sys
from types import ModuleType


def _repair_preclosed_stdio() -> None:
    for target_fd, flags in ((1, os.O_WRONLY), (2, os.O_WRONLY)):
        try:
            os.fstat(target_fd)
            continue
        except OSError:
            pass
        devnull = -1
        try:
            devnull = os.open(os.devnull, flags)
            if devnull != target_fd:
                os.dup2(devnull, target_fd)
        except OSError:
            pass
        finally:
            if devnull >= 0 and devnull != target_fd:
                try:
                    os.close(devnull)
                except OSError:
                    pass


def _silence_stdout(stream: object) -> None:
    try:
        fd = stream.fileno()  # type: ignore[attr-defined]
    except (AttributeError, OSError, ValueError):
        return
    if isinstance(fd, bool) or not isinstance(fd, int) or fd < 0:
        return
    devnull = -1
    try:
        devnull = os.open(os.devnull, os.O_WRONLY)
        if devnull != fd:
            os.dup2(devnull, fd)
    except OSError:
        pass
    finally:
        if devnull >= 0 and devnull != fd:
            try:
                os.close(devnull)
            except OSError:
                pass


def _load_run_module() -> ModuleType:
    """Load sibling run.py without colliding with package-level `hello.run` function."""
    if __package__:
        existing = sys.modules.get(f"{__package__}.run")
        if isinstance(existing, ModuleType) and callable(getattr(existing, "main", None)):
            return existing
    run_path = Path(__file__).resolve().with_name("run.py")
    module_name = f"{__package__}._run_mod" if __package__ else "teeny_hello_tool_run"
    spec = importlib.util.spec_from_file_location(module_name, run_path)
    if spec is None or spec.loader is None:
        raise ImportError(f"cannot load {run_path}")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def run(
    argv: Sequence[str] | None = None,
    env: Mapping[str, str] | None = None,
) -> int:
    try:
        _repair_preclosed_stdio()
        if argv is not None and (
            isinstance(argv, (str, bytes, bytearray, memoryview, range))
            or not isinstance(argv, Sequence)
        ):
            return 2
        mod = _load_run_module()
        out = sys.stdout
        try:
            rc = int(mod.main(sys.argv[1:] if argv is None else argv, env=env))
        except SystemExit as exc:
            if exc.code is None:
                rc = 0
            elif isinstance(exc.code, int) and not isinstance(exc.code, bool):
                rc = exc.code
            else:
                rc = 1
        if out is not None and not getattr(out, "closed", False):
            try:
                out.flush()
            except (BrokenPipeError, OSError, ValueError):
                _silence_stdout(out)
                return 1
        return rc
    except KeyboardInterrupt:
        return 130


if __name__ == "__main__":
    raise SystemExit(run())
