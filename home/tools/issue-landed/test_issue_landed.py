from __future__ import annotations

import os
import subprocess
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from run import _parse_files_list, _path_landed


def test_parse_files_list() -> None:
    body = """### Files
- `hands/lib/teeny_hands/requests.py`
- `home/tools/issue-landed/run.py`

### Notes
Some text.
"""
    files = _parse_files_list(body)
    assert files == ["hands/lib/teeny_hands/requests.py", "home/tools/issue-landed/run.py"]


def test_path_landed(tmp_path: Path) -> None:
    repo = tmp_path / "repo"
    repo.mkdir()
    subprocess.run(["git", "init", str(repo)], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "Test"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "test@example.com"], check=True, capture_output=True)

    f = repo / "foo.py"
    f.write_text("print(1)")
    subprocess.run(["git", "-C", str(repo), "add", "foo.py"], check=True, capture_output=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-m", "feat: add foo (#920)"], check=True, capture_output=True)

    assert _path_landed(str(repo), 920, "foo.py") is True
    assert _path_landed(str(repo), 921, "foo.py") is False
