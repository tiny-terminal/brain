"""Safety tests for teeny_hands.x.profile: URI special characters, @-prefixed operator handles, and corrupt read_at degradation."""

from __future__ import annotations

import sqlite3
import tempfile
import unittest
from pathlib import Path

from . import support  # noqa: F401
from teeny_hands.x import profile

KEYS = {"X_API_KEY": "k", "X_API_SECRET": "s", "X_ACCESS_TOKEN": "t", "X_ACCESS_TOKEN_SECRET": "ts"}
NOW = 1_789_369_200.0


class XProfileSafety759Test(unittest.TestCase):
    def test_disclosure_accepts_at_prefixed_operator_and_rejects_newline_handle(self) -> None:
        ok, why = profile.disclosure("automated bot run by @steven.", "@steven")
        self.assertTrue(ok, why)
        self.assertFalse(profile.disclosure("automated bot run by @steven", "@steven\nbad")[0])

    def test_check_reads_db_inside_directory_with_uri_special_chars(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            weird_dir = Path(tmp) / "dir?with#special%20chars"
            weird_dir.mkdir()
            db_path = weird_dir / "hands.db"
            conn = sqlite3.connect(db_path)
            try:
                profile.remember(conn, " @tinyterminal_ ", {"id": 123, "description": "automated bot by @steven"}, NOW - 60)
                conn.commit()
            finally:
                conn.close()
            status, detail = profile.check(db_path, {**KEYS, "X_OPERATOR_HANDLE": "@steven"}, now=NOW)
            self.assertEqual(status, "ok", detail)

    def test_check_warns_instead_of_crashing_on_corrupt_or_nan_read_at(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "hands.db"
            conn = sqlite3.connect(db_path)
            try:
                conn.execute(profile.SCHEMA.strip())
                conn.execute("INSERT INTO x_profile VALUES ('tinyterminal_', '1', 'Teeny', 'automated by @steven', 'corrupt-ts')")
                conn.commit()
            finally:
                conn.close()
            status, detail = profile.check(db_path, {**KEYS, "X_OPERATOR_HANDLE": "@steven"}, now=NOW)
            self.assertEqual(status, "warn")
            self.assertIn("timestamp", detail)
            self.assertEqual(profile.check(db_path, {**KEYS, "X_OPERATOR_HANDLE": "@steven\n"}, now=NOW)[0], "warn")

    def test_remember_does_not_implicitly_commit_open_transaction(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            db_path = Path(tmp) / "hands.db"
            conn = sqlite3.connect(db_path)
            try:
                conn.execute("CREATE TABLE other (x INTEGER)")
                conn.execute("INSERT INTO other VALUES (1)")
                profile.remember(conn, "tinyterminal_", {"id": "1", "description": "automated by @steven"}, NOW)
                conn.rollback()
                rows = conn.execute("SELECT * FROM other").fetchall()
                self.assertEqual(rows, [])
            finally:
                conn.close()


if __name__ == "__main__":
    unittest.main()
