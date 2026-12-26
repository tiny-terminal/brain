"""Safety tests for teeny_hands.call.counts: lone UTF-16 surrogates, SQLite
int64 status/id bounds, bool-as-int row IDs, malformed row shapes, and kind
validation."""

from __future__ import annotations

import unittest

from .support import Scratch
from teeny_hands.call import counts, services


class CountsSafetyTest(Scratch):
    def _svc(self) -> services.Service:
        return services.configured()["fake-svc"]

    def test_lone_surrogates_in_reserve_and_record_are_scrubbed_and_persisted(self) -> None:
        svc = self._svc()
        row_id = counts.reserve(svc, "read", "GET\ud800", "/posts/\udfff1")
        counts.record({"id": row_id}, "ok\ud800", detail="bad\ud801detail", status=200)
        counts.record(
            {"service": "svc\ud800name", "method": "POST\ud802", "path": "/x\udfff", "kind": "write"},
            "refused\ud803",
            detail="why\ud804",
        )
        rows = self.log()
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[0]["method"], "GET\ufffd")
        self.assertEqual(rows[0]["path"], "/posts/\ufffd1")
        self.assertEqual(rows[0]["outcome"], "ok\ufffd")
        self.assertEqual(rows[0]["detail"], "bad\ufffddetail")
        self.assertEqual(rows[1]["service"], "svc\ufffdname")
        self.assertEqual(rows[1]["method"], "POST\ufffd")
        self.assertEqual(rows[1]["path"], "/x\ufffd")
        self.assertEqual(rows[1]["outcome"], "refused\ufffd")
        self.assertEqual(rows[1]["detail"], "why\ufffd")
        for r in rows:
            for val in r.values():
                if isinstance(val, str):
                    val.encode("utf-8")

    def test_bool_huge_or_invalid_row_id_does_not_clobber_reserved_row_or_overflow(self) -> None:
        svc = self._svc()
        first_id = counts.reserve(svc, "read", "GET", "/posts")
        counts.record({"id": first_id}, "ok", status=200)

        for bad_id in (True, False, 0, -5, 10**400, 10**500, "1", {"nested": 1}):
            counts.record({"id": bad_id, "service": "untrusted"}, "refused", detail="bad id")

        rows = self.log()
        self.assertEqual(rows[0]["id"], first_id)
        self.assertEqual(rows[0]["outcome"], "ok")
        self.assertEqual(rows[0]["status"], 200)
        self.assertEqual(len(rows), 9)
        self.assertTrue(all(r["sent"] == 0 and r["outcome"] == "refused" for r in rows[1:]))

    def test_huge_int_or_bool_status_and_non_scalar_row_fields_do_not_crash(self) -> None:
        for bad_status in (True, False, 10**400, -(10**400), 2**63, -(2**63) - 1):
            counts.record(
                {"service": "fake-svc", "method": ["GET"], "path": {"p": 1}, "kind": "bogus"},
                "error",
                detail={"code": 500},  # type: ignore[arg-type]
                status=bad_status,  # type: ignore[arg-type]
            )
        counts.record(None, "refused", detail=12345, status=503)  # type: ignore[arg-type]
        rows = self.log()
        self.assertEqual(len(rows), 7)
        for r in rows[:6]:
            self.assertIsNone(r["status"])
            self.assertIsNone(r["method"])
            self.assertIsNone(r["path"])
            self.assertIsNone(r["kind"])
            self.assertEqual(r["detail"], "{'code': 500}")
        self.assertEqual(rows[6]["service"], "?")
        self.assertEqual(rows[6]["status"], 503)
        self.assertEqual(rows[6]["detail"], "12345")

    def test_unknown_kind_is_rejected_instead_of_silently_using_writes(self) -> None:
        svc = self._svc()
        for bad_kind in ("", "other", "READ", None, True):
            with self.assertRaises(ValueError):
                counts.limit(svc, bad_kind)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                counts.check(svc, bad_kind)  # type: ignore[arg-type]
            with self.assertRaises(ValueError):
                counts.reserve(svc, bad_kind, "GET", "/posts")  # type: ignore[arg-type]


if __name__ == "__main__":
    unittest.main()
