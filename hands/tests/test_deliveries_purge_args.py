"""I refuse arguments to bin/deliveries-purge instead of purging anyway."""

from __future__ import annotations

import subprocess
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "bin" / "deliveries-purge"


@pytest.mark.parametrize("args", [["--dry-run"], ["purge"], ["extra", "args"]])
def test_arguments_refused_before_any_purge(args: list[str]) -> None:
    result = subprocess.run(
        ["bash", str(_SCRIPT), *args], capture_output=True, text=True
    )
    assert result.returncode == 2
    assert "usage: bin/deliveries-purge (no arguments)" in result.stderr
