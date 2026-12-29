"""Safety regression tests for hands/lib/teeny_hands/git_cli.py."""
from __future__ import annotations

import contextlib
import io
import json
import unittest
from unittest import mock

from teeny_hands import git, git_cli


class GitCli761SafetyTest(unittest.TestCase):
    def _run_main(self, argv: object, strict_stderr: bool = False) -> tuple[int, dict]:
        out = io.StringIO()
        raw_err = io.BytesIO()
        err = io.TextIOWrapper(raw_err, encoding="utf-8", errors="strict") if strict_stderr else io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = git_cli.main(argv)  # type: ignore[arg-type]
        if strict_stderr:
            err.flush()
        lines = out.getvalue().splitlines()
        self.assertEqual(len(lines), 1)
        return code, json.loads(lines[0])

    def test_parser_sets_verb_dest_and_dispatches_check_and_whoami(self) -> None:
        parsed = git_cli.parser().parse_args(["whoami"])
        self.assertEqual(parsed.verb, "whoami")
        self.assertFalse(parsed.takes_body)

        with mock.patch.object(git, "identity", return_value=("Teeny", "teeny@example.com")) as m_id,                 mock.patch.object(git, "check", return_value={"git": "2.43.0"}) as m_chk:
            code, payload = self._run_main(["whoami"])
            self.assertEqual((code, payload), (0, {"ok": True, "name": "Teeny", "email": "teeny@example.com"}))
            m_id.assert_called_once_with()

            code, payload = self._run_main(("check",))
            self.assertEqual((code, payload), (0, {"ok": True, "git": "2.43.0"}))
            m_chk.assert_called_once_with()

    def test_main_rejects_missing_verb_malformed_argv_and_lone_surrogates(self) -> None:
        code, payload = self._run_main([])
        self.assertEqual((code, payload), (1, {"ok": False, "error": "hands/git needs a verb"}))

        for bad_argv in (["\ud800"], ["whoami", "\udcff"], [None], "whoami"):
            with self.subTest(argv=repr(bad_argv)):
                code, payload = self._run_main(bad_argv, strict_stderr=True)
                self.assertEqual((code, payload), (1, {"ok": False, "error": "bad arguments to hands/git"}))


if __name__ == "__main__":
    unittest.main()
