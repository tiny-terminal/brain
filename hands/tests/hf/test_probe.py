"""The leak probe refuses a torn ask before any model loads."""

from __future__ import annotations

import importlib.util
import io
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

PROBE = Path(__file__).resolve().parents[2] / "lib" / "teeny_hands" / "hf" / "probe.py"
spec = importlib.util.spec_from_file_location("hf_probe", PROBE)
probe = importlib.util.module_from_spec(spec)
spec.loader.exec_module(probe)


class ProbeAskTest(unittest.TestCase):
    def ask(self, payload) -> None:
        with mock.patch.object(sys, "stdin", io.StringIO(json.dumps(payload))):
            probe.main(["probe.py", "staged"])

    def test_a_prompts_string_is_not_asked_letter_by_letter(self):
        with self.assertRaises(ValueError):
            self.ask({"prompts": "hello"})

    def test_a_non_string_prompt_is_refused(self):
        with self.assertRaises(ValueError):
            self.ask({"prompts": ["fine", 7]})

    def test_a_count_that_is_not_a_whole_number_is_refused(self):
        for payload in ({"prompts": ["hi"], "samples": True},
                        {"prompts": ["hi"], "samples": 2.9},
                        {"prompts": ["hi"], "max_new_tokens": "64"}):
            with self.subTest(payload=payload):
                with self.assertRaises(ValueError):
                    self.ask(payload)

    def test_an_ask_that_is_not_an_object_is_refused(self):
        with self.assertRaises(ValueError):
            self.ask(["hi"])


if __name__ == "__main__":
    unittest.main()
