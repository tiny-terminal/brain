"""Safety tests for hands/lib/teeny_hands/upstream/cli.py."""

from __future__ import annotations

import base64
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
LIB = HERE.parent / "lib"
if str(LIB) not in sys.path:
    sys.path.insert(0, str(LIB))

from teeny_hands import hand  # noqa: E402
from teeny_hands.upstream import cli  # noqa: E402

T0 = 1_789_369_200.0


class UpstreamSafetyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name).resolve()
        (self.root / "secrets").mkdir()
        (self.root / "secrets" / "teeny.env").write_text("DRY_RUN=0\n", encoding="utf-8")
        (self.root / "core").mkdir()
        self._env = dict(os.environ)
        os.environ["TEENY_ROOT"] = str(self.root)
        os.environ["TEENY_NOW"] = str(T0)
        os.environ.pop("DRY_RUN", None)
        hand._ENV_CACHE = None

    def tearDown(self) -> None:
        os.environ.clear()
        os.environ.update(self._env)
        hand._ENV_CACHE = None
        self.tmp.cleanup()

    def test_pin_and_check_lock_reject_each_non_dict_shape_independently(self) -> None:
        valid_pkg = '{"dependencies": {"openclaw": "2026.11.10"}}'
        valid_lock = json.dumps({
            "packages": {
                "": {"dependencies": {"openclaw": "2026.11.10"}},
                "node_modules/openclaw": {"version": "2026.11.10"},
            }
        })

        for label, pkg_text, lock_text in (
            ("bad_dependencies", '{"dependencies": ["bad"]}', valid_lock),
            ("bad_packages", valid_pkg, '{"packages": "bad"}'),
            ("bad_openclaw_entry", valid_pkg, '{"packages": {"node_modules/openclaw": "bad"}}'),
        ):
            with self.subTest(case=label):
                (self.root / "core" / "package.json").write_text(pkg_text, encoding="utf-8")
                (self.root / "core" / "package-lock.json").write_text(lock_text, encoding="utf-8")
                with self.assertRaises(hand.HandError):
                    cli.pin()

        bad_lock = json.dumps({
            "packages": {
                "": {"dependencies": {"openclaw": "2026.11.12"}},
                "node_modules/openclaw": None,
            }
        })
        with self.assertRaises(hand.HandError):
            cli._check_lock(bad_lock, "2026.11.12")  # noqa: SLF001

    def test_propose_rechecks_duplicate_inside_lock_when_race_inserts_row_during_fetch(self) -> None:
        (self.root / "core" / "package.json").write_text('{"dependencies": {"openclaw": "2026.11.10"}}', encoding="utf-8")
        (self.root / "core" / "package-lock.json").write_text(
            json.dumps({"packages": {"node_modules/openclaw": {"version": "2026.11.10"}}}),
            encoding="utf-8",
        )

        class FakeGh:
            def call(self, method, path, body=None):
                if "releases/tags/v2026.11.12" in path:
                    return {"html_url": "https://github.com/openclaw/openclaw/releases/tag/v2026.11.12", "body": "fix"}
                raise AssertionError(f"unexpected GitHub write/read after lock check: {method} {path}")

        def racing_fetch():
            conn = hand.open_db(cli._SCHEMA)  # noqa: SLF001
            try:
                with hand.transaction(conn):
                    conn.execute(
                        "INSERT INTO pin_proposals (tag, at, repo, number) VALUES (?, ?, ?, ?)",
                        ("2026.11.12", T0, "tiny-terminal/brain", 99),
                    )
            finally:
                conn.close()
            return {"version": "2026.11.12"}

        with mock.patch("teeny_hands.gh.actions.open_pr", side_effect=AssertionError("must not open PR")), \
             self.assertRaises(hand.Refused) as ctx:
            cli.propose(None, {"version": "2026.11.12", "why": "security update"}, gh=FakeGh(), fetch=racing_fetch)
        self.assertEqual(ctx.exception.detail.get("rule"), "once")

    def test_contents_push_bump_and_npm_lock_wrap_decode_list_ref_and_subprocess_errors(self) -> None:
        class BadApi:
            def call(self, method, path, body=None):
                if "contents/core/package.json" in path:
                    return {"content": "!!!not-base64!!!", "sha": "abc"}
                return []

        with self.assertRaises(hand.HandError):
            cli._contents(BadApi(), "tiny-terminal/brain", "core/package.json")  # noqa: SLF001

        class ListRefApi:
            def call(self, method, path, body=None):
                if "contents/core/package.json" in path:
                    raw = base64.b64encode(b'{"dependencies":{"openclaw":"2026.11.10"}}').decode()
                    return {"content": raw, "sha": "s1"}
                if "contents/core/package-lock.json" in path:
                    raw = base64.b64encode(b'{}').decode()
                    return {"content": raw, "sha": "s2"}
                if "git/ref/heads/main" in path:
                    return [{"ref": "refs/heads/main-old"}]
                return {}

        good_lock = json.dumps({
            "packages": {
                "": {"dependencies": {"openclaw": "2026.11.12"}},
                "node_modules/openclaw": {"version": "2026.11.12", "resolved": "https://registry.npmjs.org/openclaw/-/2026.11.12.tgz"},
            }
        })
        with self.assertRaises(hand.HandError):
            cli._push_bump(ListRefApi(), "tiny-terminal/brain", "2026.11.12", "teeny/b", lambda *a: good_lock)  # noqa: SLF001

        with mock.patch("subprocess.run", side_effect=subprocess.TimeoutExpired(cmd=["npm"], timeout=300)):
            with self.assertRaises(hand.HandError):
                cli.npm_lock("{}", "{}", "2026.11.12")


if __name__ == "__main__":
    unittest.main()
