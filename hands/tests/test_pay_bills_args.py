"""I refuse arguments to bin/pay-bills instead of paying anyway."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "bin" / "pay-bills"


@pytest.mark.parametrize("args", [["--dry-run"], ["check"], ["extra", "args"]])
def test_arguments_refused_before_any_payment(args: list[str]) -> None:
    result = subprocess.run(
        ["bash", str(_SCRIPT), *args], capture_output=True, text=True
    )
    assert result.returncode == 2
    assert "usage: bin/pay-bills (no arguments)" in result.stderr
