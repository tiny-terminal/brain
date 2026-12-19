"""bin/lib/answer.py: an answer nested too deeply is a clean refusal."""

from __future__ import annotations

import json
import subprocess
import sys
import unittest
from pathlib import Path

ANSWER = Path(__file__).resolve().parents[2] / "bin" / "lib" / "answer.py"


class AnswerNestedTooDeeply(unittest.TestCase):
    def read(self, text: str) -> "subprocess.CompletedProcess[bytes]":
        return subprocess.run([sys.executable, str(ANSWER)], input=text.encode(), capture_output=True, check=False)

    def test_a_deeply_nested_answer_is_refused_not_a_traceback(self):
        for text in ("[" * 10000 + "]" * 10000,
                     '{"action": "post", "body": "one\ntwo", "deep": ' + "[" * 10000 + "]" * 10000 + "}"):
            with self.subTest(text=text[:24]):
                got = self.read(text)
                self.assertEqual((got.returncode, got.stdout), (1, b""))
                self.assertIn(b"nested too deeply", got.stderr)
                self.assertNotIn(b"Traceback", got.stderr)

    def test_an_ordinary_answer_still_reads(self):
        got = self.read('{"action": "post", "text": "hi", "n": [1, [2, [3]]]}')
        self.assertEqual(got.returncode, 0, got.stderr)
        self.assertEqual(json.loads(got.stdout), [{"action": "post", "text": "hi", "n": [1, [2, [3]]]}])


if __name__ == "__main__":
    unittest.main()
