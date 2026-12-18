"""I refuse arguments to bin/goals-check instead of checking anyway."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "bin" / "goals-check"


@pytest.mark.parametrize("args", [["--dry-run"], ["check"], ["extra", "args"]])
def test_arguments_refused_before_any_check(args: list[str]) -> None:
    result = subprocess.run(
        ["bash", str(_SCRIPT), *args], capture_output=True, text=True
    )
    assert result.returncode == 2
    assert "usage: bin/goals-check (no arguments)" in result.stderr
