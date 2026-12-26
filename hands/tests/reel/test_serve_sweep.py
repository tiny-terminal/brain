"""deploy/reel/serve.py: sweep() keeps active tasks' staged bgm_file beds
while removing stale orphaned beds."""

from __future__ import annotations

import ast
import os
import re
import shutil
import tempfile
import time
import types
import unittest
from pathlib import Path

_HANDS_DIR = next(p for p in Path(__file__).resolve().parents if p.name == "hands")
_REPO = _HANDS_DIR.parent
_SERVE = _REPO / "deploy" / "reel" / "serve.py"


def _load_sweep(root: Path, active_tasks: set[str]):
    tree = ast.parse(_SERVE.read_text(encoding="utf-8"), filename=str(_SERVE))
    funcs = [n for n in tree.body if isinstance(n, ast.FunctionDef) and n.name in ("_entries", "sweep")]
    mod = ast.Module(body=funcs, type_ignores=[])
    tasks = root / "tasks"
    local_videos = root / "local_videos"
    cuts = root / "cuts"
    beds = root / "bgm"
    for d in (tasks, local_videos, cuts, beds):
        d.mkdir(parents=True, exist_ok=True)
    ns = {
        "os": os,
        "re": re,
        "shutil": shutil,
        "time": time,
        "TASKS": str(tasks),
        "LOCAL_VIDEOS": str(local_videos),
        "CUTS": str(cuts),
        "BEDS": str(beds),
        "_forget": lambda _name: None,
        "policy": types.SimpleNamespace(stale=lambda entries, now, max_age: [n for n, m in entries if now - m > max_age]),
        "sm": types.SimpleNamespace(state=types.SimpleNamespace(get_task=lambda tid: {"id": tid} if tid in active_tasks else None)),
        "tm": types.SimpleNamespace(is_task_busy=lambda task: True),
    }
    exec(compile(mod, str(_SERVE), "exec"), ns)
    return ns["sweep"], beds


class SweepBedTest(unittest.TestCase):
    def test_sweep_keeps_active_task_bed_and_removes_orphaned_bed(self):
        with tempfile.TemporaryDirectory() as tmp:
            sweep, beds = _load_sweep(Path(tmp), {"active-1"})
            active_bed = beds / "teeny-active-1-bed.mp3"
            orphan_bed = beds / "teeny-gone-2-bed.wav"
            for p in (active_bed, orphan_bed):
                p.write_bytes(b"audio")
                os.utime(p, (1.0, 1.0))

            sweep(60.0)

            self.assertTrue(active_bed.exists())
            self.assertFalse(orphan_bed.exists())


if __name__ == "__main__":
    unittest.main()
