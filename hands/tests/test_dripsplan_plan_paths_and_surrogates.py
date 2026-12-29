"""Regression tests for dripsplan.plan path hygiene, broken PathLike handling, filler sources, and unpaired surrogates."""
from __future__ import annotations

import json
import os
import tempfile
import unittest
from pathlib import Path

from teeny_hands.dripsplan import config, plan

GOOD_YAML = "recipient: teeny\nnote: clean\nentries:\n  - tiny-terminal/refusal-ledger\nweights: [100]\n"


class _BrokenPathLike(os.PathLike):
    def __fspath__(self) -> str:
        raise TypeError("broken fspath")



class _RuntimeBrokenPathLike(os.PathLike):
    def __fspath__(self) -> str:
        raise RuntimeError("unexpected pathlike failure")


class _BytesPathLike(os.PathLike):
    def __fspath__(self) -> bytes:  # type: ignore[override]
        return b"drips.yaml"


class DripsplanPlanPathsAndSurrogatesTest(unittest.TestCase):
    def test_plan_rejects_whitespace_multiline_surrogate_filler_and_broken_pathlike_paths(self) -> None:
        bad_paths = (
            "",
            "   ",
            "bad\nforged: line\n.yaml",
            "bad\rpath.yaml",
            "bad\udcff.yaml",
            "bad\u2028.yaml",
            "\u3164",
            "drips\u2800.yaml",
            "drips\ufe0f.yaml",
            "\u0301",
            b"drips.yaml",
            _BrokenPathLike(),
            _RuntimeBrokenPathLike(),
            _BytesPathLike(),
        )
        for bad_path in bad_paths:
            with self.subTest(path=repr(bad_path)):
                with self.assertRaises(config.ConfigError) as ctx:
                    plan.plan(bad_path, source="clean.yaml")
                self.assertEqual(ctx.exception.issues, ["invalid config path"])

    def test_emit_and_plan_reject_invisible_filler_and_combining_only_sources(self) -> None:
        good_doc = {
            "recipient": "teeny",
            "note": "clean",
            "entries": ["tiny-terminal/refusal-ledger"],
            "weights": [100],
        }
        with tempfile.TemporaryDirectory() as tmp:
            cfg = Path(tmp) / "drips.yaml"
            cfg.write_text(GOOD_YAML, encoding="utf-8")
            for bad_source in ("\u3164", "\uffa0", "\u2800", "\ufe0f", "\u0301", _BrokenPathLike(),
            _RuntimeBrokenPathLike(), _BytesPathLike()):
                with self.subTest(source=repr(bad_source)):
                    with self.assertRaises(config.ConfigError) as ctx_emit:
                        plan.emit(good_doc, source=bad_source)
                    self.assertEqual(ctx_emit.exception.issues, ["invalid config source"])

                    with self.assertRaises(config.ConfigError) as ctx_plan:
                        plan.plan(cfg, source=bad_source)
                    self.assertEqual(ctx_plan.exception.issues, ["invalid config source"])

    def test_write_json_rejects_unpaired_utf16_surrogates(self) -> None:
        for bad_value in (
            {"note": "bad\ud800text"},
            {"bad\udcffkey": 1},
            ["nested", ("\udbff",)],
        ):
            with self.subTest(value=repr(bad_value)):
                with self.assertRaises(ValueError):
                    plan.write_json(bad_value)


    def test_write_json_allows_valid_surrogate_pairs_and_reversed_pairs_fail(self) -> None:
        rendered = plan.write_json({"note": "\ud83d\ude00", "emoji": "😀"})
        self.assertEqual(rendered, '{"emoji":"\\ud83d\\ude00","note":"\\ud83d\\ude00"}\n')
        self.assertEqual(json.loads(rendered), {"emoji": "😀", "note": "😀"})
        with self.assertRaises(ValueError):
            plan.write_json({"note": "\ude00\ud83d"})

if __name__ == "__main__":
    unittest.main()
