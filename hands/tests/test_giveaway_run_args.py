"""I refuse arguments to bin/giveaway-run instead of settling anyway."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "bin" / "giveaway-run"


@pytest.mark.parametrize("args", [["--dry-run"], ["check"], ["extra", "args"]])
def test_arguments_refused_before_any_settlement(args: list[str]) -> None:
    result = subprocess.run(
        ["bash", str(_SCRIPT), *args], capture_output=True, text=True
    )
    assert result.returncode == 2
    assert "usage: bin/giveaway-run (no arguments)" in result.stderr
