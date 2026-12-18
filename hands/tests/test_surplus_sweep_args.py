"""I refuse arguments to bin/surplus-sweep instead of running anyway."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "bin" / "surplus-sweep"


@pytest.mark.parametrize("args", [["--dry-run"], ["extra"], ["extra", "args"]])
def test_arguments_refused_before_any_work(args: list[str]) -> None:
    result = subprocess.run(["bash", str(_SCRIPT), *args], capture_output=True, text=True)
    assert result.returncode == 2
    assert "usage: bin/surplus-sweep (no arguments)" in result.stderr
