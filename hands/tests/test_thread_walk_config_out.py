"""home/tools/thread-walk: where a config's `json` flatten is written."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "thread-walk" / "run.py"
UUID = "11111111-2222-3333-4444-555555555555"
FAKE_CLI = """#!/bin/sh
printf '%s' '{"status":"ok","result":{"json":{"comments":[],"has_more":false,"count":0}}}'
"""


class ConfigOutTest(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # As bin/box lays it out: the mind's home, and the tool's own folder.
        self.home = Path(tmp.name) / "home"
        self.folder = Path(tmp.name) / "box" / "tools" / "thread-walk"
        self.folder.mkdir(parents=True)
        (self.home / "work").mkdir(parents=True)
        self.cli = self.home / "bin" / "teeny"
        self.cli.parent.mkdir()
        self.cli.write_text(FAKE_CLI, encoding="utf-8")
        self.cli.chmod(0o755)

    def boxed(self, out: str, *args: str) -> None:
        (self.home / "work" / "thread-walk.json").write_text(
            json.dumps({"threads": [UUID], "json": out, "quiet": True}), encoding="utf-8")
        proc = subprocess.run([sys.executable, "-I", str(TOOL), *args], cwd=self.folder, capture_output=True,
                              text=True, env={"PATH": os.defpath, "TEENY_CLI": str(self.cli)}, timeout=60)
        self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)

    def test_a_boxed_config_writes_work_where_the_mind_reads_it(self) -> None:
        self.boxed("work/last.json")
        self.assertIn(UUID, json.loads((self.home / "work" / "last.json").read_text(encoding="utf-8")))
        self.assertFalse((self.folder / "work").exists())
        self.boxed("work//repeated.json")
        self.assertIn(UUID, json.loads((self.home / "work" / "repeated.json").read_text(encoding="utf-8")))

    def test_a_config_cannot_overwrite_itself_as_json_output(self) -> None:
        cfg_path = self.home / "work" / "thread-walk.json"
        raw = json.dumps({"threads": [UUID], "json": "work/thread-walk.json", "quiet": True})
        cfg_path.write_text(raw, encoding="utf-8")
        proc = subprocess.run([sys.executable, "-I", str(TOOL)], cwd=self.folder, capture_output=True,
                              text=True, env={"PATH": os.defpath, "TEENY_CLI": str(self.cli)}, timeout=60)
        self.assertNotEqual(proc.returncode, 0)
        self.assertEqual(cfg_path.read_text(encoding="utf-8"), raw)

        cfg_path.unlink()
        saved_path = self.home / "work" / "saved.json"
        saved_raw = json.dumps({"threads": [UUID], "json": "work/saved.json", "quiet": True})
        saved_path.write_text(saved_raw, encoding="utf-8")
        cfg_path.symlink_to("saved.json")
        proc_sym = subprocess.run([sys.executable, "-I", str(TOOL)], cwd=self.folder, capture_output=True,
                                  text=True, env={"PATH": os.defpath, "TEENY_CLI": str(self.cli)}, timeout=60)
        self.assertNotEqual(proc_sym.returncode, 0)
        self.assertTrue(cfg_path.is_symlink())
        self.assertEqual(saved_path.read_text(encoding="utf-8"), saved_raw)

        alias_out = self.home / "work" / "alias.json"
        alias_out.symlink_to("saved.json")
        alias_raw = json.dumps({"threads": [UUID], "json": "work/alias.json", "quiet": True})
        saved_path.write_text(alias_raw, encoding="utf-8")
        proc_out_sym = subprocess.run([sys.executable, "-I", str(TOOL)], cwd=self.folder, capture_output=True,
                                      text=True, env={"PATH": os.defpath, "TEENY_CLI": str(self.cli)}, timeout=60)
        self.assertNotEqual(proc_out_sym.returncode, 0)
        self.assertEqual(saved_path.read_text(encoding="utf-8"), alias_raw)

    def test_a_path_outside_work_and_the_flag_are_kept_as_given(self) -> None:
        self.boxed("last.json")
        self.assertTrue((self.folder / "last.json").is_file())
        self.boxed("work/last.json", "--config", str(self.home / "work" / "thread-walk.json"),
                   "--json", "work/flag.json")
        self.assertTrue((self.folder / "work" / "flag.json").is_file())


if __name__ == "__main__":
    unittest.main()
