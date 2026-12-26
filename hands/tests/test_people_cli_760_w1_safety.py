"""Safety regression tests for hands/lib/teeny_hands/people/cli.py."""
from __future__ import annotations

import io
import json
import os
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from pathlib import Path
from unittest import mock

from teeny_hands import hand, stimuli
from teeny_hands.people import cli

T0 = 1_789_369_200.0


class PeopleCli760SafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        hand._ENV_CACHE = None
        stimuli.add("x", "mention", "1", "hi teeny", who="ann", at=T0 - 3600)

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def run_cli(self, argv: list[str], stdin_text: str | None = None) -> tuple[int, dict]:
        out = io.StringIO()
        err = io.StringIO()
        fake_in = io.StringIO(stdin_text) if stdin_text is not None else io.StringIO("")
        with mock.patch("sys.stdin", fake_in), redirect_stdout(out), redirect_stderr(err):
            code = cli.main(argv)
        text = out.getvalue()
        text.encode("utf-8")
        return code, json.loads(text.strip().splitlines()[-1])

    def test_get_and_forget_reject_control_and_lone_surrogate_who_without_encode_crash(self) -> None:
        for verb in ("get", "forget"):
            for bad_who in ("ann\x00", "ann\n", "ann\x1b[31m", "ann\x85", "ann\ud800"):
                code, got = self.run_cli([verb, "x", bad_who])
                self.assertEqual(code, 1, (verb, repr(bad_who)))
                self.assertFalse(got["ok"])
                self.assertEqual(got["error"], "who is the handle or address they wrote from")

        code, got = self.run_cli(["get", "x", "@ANN"])
        self.assertEqual((code, got["person"]["who"]), (0, "ann"))

    def test_promise_guards_huge_int_float_overflow_and_control_surrogate_fields(self) -> None:
        huge = str(10**400)
        for raw, expected_error in (
            (
                '{"surface": "x", "who": "ann", "what": "ship", "due_in_hours": ' + huge + "}",
                "due_in_hours is a number",
            ),
            (
                '{"surface": "x", "who": "ann", "what": "ship", "due_at": ' + huge + "}",
                f"a promise comes due within {cli.records.MAX_PROMISE_DAYS} days",
            ),
            (
                '{"surface": "x", "who": "ann\\nother", "what": "ship", "due_in_hours": 24}',
                "who is the handle or address they wrote from",
            ),
            (
                '{"surface": "x", "who": "ann", "what": "ship\\ud800it", "due_in_hours": 24}',
                "stdin contains invalid control or surrogate characters",
            ),
            (
                '{"surface": "x", "who": "ann", "what": "ship\\u001b[31mit", "due_in_hours": 24}',
                "stdin contains invalid control or surrogate characters",
            ),
        ):
            code, got = self.run_cli(["promise"], stdin_text=raw)
            self.assertEqual(code, 1, raw[:60])
            self.assertFalse(got["ok"])
            self.assertEqual(got["error"], expected_error)

        code, made = self.run_cli(
            ["promise"],
            stdin_text='{"surface": "x", "who": "ann", "what": "ship timer", "due_in_hours": 24}',
        )
        self.assertEqual((code, made["who"]), (0, "ann"))

    def test_kept_and_drop_guard_64bit_sqlite_ids_and_control_surrogate_notes(self) -> None:
        _, made = self.run_cli(
            ["promise"],
            stdin_text='{"surface": "x", "who": "ann", "what": "ship timer", "due_in_hours": 24}',
        )
        pid = made["promise"]

        for verb in ("kept", "drop"):
            for bad_id in (0, -1, True, 2**63, 10**40):
                code, got = self.run_cli([verb], stdin_text=json.dumps({"id": bad_id}))
                self.assertEqual(code, 1, (verb, bad_id))
                self.assertEqual(got["error"], "needs {id}")

            for bad_raw in (
                f'{{"id": {pid}, "note": "bad\\ud800note"}}',
                f'{{"id": {pid}, "note": "bad\\u0000note"}}',
            ):
                code, got = self.run_cli([verb], stdin_text=bad_raw)
                self.assertEqual(code, 1)
                self.assertEqual(got["error"], "stdin contains invalid control or surrogate characters")

        code, closed = self.run_cli(["kept"], stdin_text=json.dumps({"id": pid, "note": "shipped"}))
        self.assertEqual((code, closed["status"]), (0, "kept"))


if __name__ == "__main__":
    unittest.main()
