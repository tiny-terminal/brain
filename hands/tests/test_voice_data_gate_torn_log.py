"""A log whose last line was cut short: the new report starts on its own
line, so a pass still leaves a row that can be read back."""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "voice-data-gate" / "run.py"


class TornLog(unittest.TestCase):
    def test_a_report_after_a_torn_line_is_its_own_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp)
            (home / "work").mkdir()
            records = [
                {"id": f"r{n}", "messages": [{"role": "user", "content": "say it"},
                                             {"role": "assistant", "content": f"invented line {n}"}]}
                for n in range(20)
            ]
            (home / "data.jsonl").write_text("".join(json.dumps(r) + "\n" for r in records))
            (home / "labels.json").write_text(json.dumps({f"r{n}": "own" for n in range(20)}))
            log = home / "work" / "voice-data-gate.jsonl"
            log.write_text('{"pass": tru')  # cut short, no newline
            proc = subprocess.run(
                [sys.executable, "-I", str(TOOL), "--data", "data.jsonl",
                 "--manifest", "labels.json"],
                cwd=home, capture_output=True, text=True, timeout=60,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            lines = log.read_text().splitlines()
            self.assertEqual(lines[0], '{"pass": tru')
            self.assertTrue(json.loads(lines[1])["pass"])


if __name__ == "__main__":
    unittest.main()
