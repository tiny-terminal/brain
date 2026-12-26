"""Safety regression tests for hands/lib/teeny_hands/media/cli.py."""

from __future__ import annotations

import contextlib
import io
import json
import unittest

from teeny_hands import hand
from teeny_hands.media import cli, flavors


class MediaCliSafetyTest(unittest.TestCase):
    def test_video_parser_supports_custom_subset_registry_without_keyerror(self) -> None:
        subset = {
            "custom": flavors.Flavor(
                name="custom",
                summary="custom test flavor",
                kinds=("video",),
                default_step="run",
                shares_video_cap=False,
                steps=(flavors.Step("run", lambda a, b: {"ran": True}, "run custom step", takes_body=False),),
            )
        }
        p = cli.parser("video", registry=subset)
        args = p.parse_args(["custom"])
        self.assertEqual(args.handler(args, None), {"ran": True})

    def test_parser_and_main_reject_unsupported_media_kind(self) -> None:
        with self.assertRaises(hand.HandError):
            cli.parser("audio")
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cli.main("audio", ["list"])
        self.assertEqual(code, 1)
        self.assertFalse(json.loads(out.getvalue())["ok"])

    def test_bounded_arguments_reject_unicode_digits_and_underscores(self) -> None:
        img = cli.parser("image")
        for bad_argv in (
            ["list", "--max", "١٠"],
            ["list", "--max", "1_0"],
            ["get", "١"],
            ["scenes", "--last", "1_6"],
        ):
            with self.subTest(argv=bad_argv), self.assertRaises(SystemExit):
                img.parse_args(bad_argv)


if __name__ == "__main__":
    unittest.main()
