"""Safety regression tests for teeny_hands.dripsplan.config (#757)."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands.dripsplan import config  # noqa: E402


class DripsplanConfigSafetyTest(unittest.TestCase):
    def test_oversized_integer_raises_config_error_not_value_error(self) -> None:
        huge = "1" * 5000
        for raw in (
            f"entries: [a/b]\nweights: [{huge}]\n",
            f"entries:\n  - a/b\nweights:\n  - {huge}\n",
        ):
            with self.subTest(raw_prefix=raw[:25]):
                with self.assertRaises(config.ConfigError):
                    config.read_text(raw)

    def test_tab_indentation_is_rejected_instead_of_spoofing_top_level_key(self) -> None:
        cases = [
            "entries:\n  - a/b\n\tnote: spoofed\nweights: [100]\n",
            "entries:\n\t- a/b\nweights: [100]\n",
            "\tentries: [a/b]\nweights: [100]\n",
        ]
        for raw in cases:
            with self.subTest(raw=repr(raw)):
                with self.assertRaises(config.ConfigError):
                    config.read_text(raw)

    def test_flow_lists_respect_quoted_commas_nested_brackets_and_reject_empty_slots(self) -> None:
        doc = config.read_text('entries: ["a,b", \'c,d\']\nweights: [50, 50]\n')
        self.assertEqual(doc["entries"], ["a,b", "c,d"])
        nested = config.read_text("entries: [[a/b, c/d]]\nweights: [100]\n")
        self.assertEqual(nested["entries"], [["a/b", "c/d"]])

        for bad_flow in (
            "entries: [a/b, ]\nweights: [100]\n",
            "entries: [, a/b]\nweights: [100]\n",
            "entries: [a/b,, c/d]\nweights: [50, 50]\n",
            "entries: [[a/b]\nweights: [100]\n",
        ):
            with self.subTest(bad_flow=repr(bad_flow)):
                with self.assertRaises(config.ConfigError):
                    config.read_text(bad_flow)

    def test_lone_surrogates_are_rejected_in_json_yaml_and_validate(self) -> None:
        with self.subTest("json_escaped_surrogate"):
            with self.assertRaises(config.ConfigError):
                config.read_text('{"entries": ["a/b"], "weights": [100], "note": "\\ud800"}')
        with self.subTest("yaml_quoted_surrogate"):
            with self.assertRaises(config.ConfigError):
                config.read_text('note: "\\ud800"\nentries: [a/b]\nweights: [100]\n')
        with self.subTest("raw_surrogate_in_text"):
            with self.assertRaises(config.ConfigError):
                config.read_text("note: bad\udfff\nentries: [a/b]\nweights: [100]\n")
        with self.subTest("validate_dict_with_surrogate"):
            with self.assertRaises(config.ConfigError):
                config.validate({"entries": ["a/b"], "weights": [100], "recipient": "bad\ud800"})


    def test_nested_flow_list_quoted_brackets_and_cyclic_direct_validate(self) -> None:
        parsed = config.read_text('entries: [["]"]]\nweights: [100]\n')
        self.assertEqual(parsed["entries"], [["]"]])

        cyclic = {"entries": ["a/b"], "weights": [100]}
        cyclic["note"] = cyclic
        with self.assertRaises(config.ConfigError):
            config.validate(cyclic)

if __name__ == "__main__":
    unittest.main()
