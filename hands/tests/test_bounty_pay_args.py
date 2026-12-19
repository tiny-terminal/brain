"""I refuse arguments to bin/bounty-pay instead of paying anyway."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "bin" / "bounty-pay"


@pytest.mark.parametrize("args", [["--dry-run"], ["check"], ["extra", "args"]])
def test_arguments_refused_before_any_payment(args: list[str]) -> None:
    result = subprocess.run(
        ["bash", str(_SCRIPT), *args], capture_output=True, text=True
    )
    assert result.returncode == 2
    assert "usage: bin/bounty-pay (no arguments)" in result.stderr
