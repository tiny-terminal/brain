"""home/tools/originals-count: my original X posts per UTC day, from the
public receipts (issue #920)."""
from __future__ import annotations

import contextlib
import datetime as dt
import importlib.util
import io
import json
import os
import stat
import subprocess
import tempfile
import threading
import tomllib
import unittest
from pathlib import Path
from unittest import mock

REPO = Path(__file__).resolve().parents[2]
TOOL = REPO / "home" / "tools" / "originals-count" / "run.py"

spec = importlib.util.spec_from_file_location("originals_count", TOOL)
oc = importlib.util.module_from_spec(spec)
spec.loader.exec_module(oc)

NOW = dt.datetime(2026, 12, 5, 9, 30, tzinfo=dt.timezone.utc)


def receipt(seq, at, kind, **ref):
    return {"seq": seq, "at": at, "kind": kind, "ref": ref, "commit": "c", "prev": "p"}


class Diary:
    """A local diary checkout: receipts/YYYY/MM/<date>.jsonl and head.json."""

    def __init__(self, root: Path):
        self.root = root

    def write(self, date: str, rows, head: int | None = None):
        path = self.root / "receipts" / date[:4] / date[5:7] / f"{date}.jsonl"
        path.parent.mkdir(parents=True, exist_ok=True)
        with path.open("a", encoding="utf-8") as fh:
            for row in rows:
                fh.write((row if isinstance(row, str) else json.dumps(row)) + "\n")
        if head is not None:
            (self.root / "head.json").write_text(json.dumps({"seq": head, "hash": "h"}))


class Base(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.diary = Diary(Path(self.tmp.name) / "diary")

    def run_tool(self, *argv, now=NOW, read=None, pulse=None):
        out, err = io.StringIO(), io.StringIO()
        args = list(argv)
        if read is None and not any(a.startswith(("source", "--source")) for a in args):
            args += ["--source", str(self.diary.root)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = oc.main(args, now=now, read=read, pulse=pulse)
        text = out.getvalue().strip()
        return code, (json.loads(text) if text else None), err.getvalue()


class CountTest(Base):
    def fixture(self):
        # One day of everything, posted on 12-03 (UTC) and pushed on 12-04,
        # plus an older post of mine from 11-25 that a later quote quotes.
        self.diary.write("2026-11-25", [receipt(1, "2026-11-25T10:00:00Z", "x.post", id="100")])
        self.diary.write("2026-12-04", [
            receipt(10, "2026-12-03T08:00:00Z", "x.post", id="201"),                      # original
            receipt(11, "2026-12-03T09:00:00Z", "x.reply", id="202", in_reply_to="900"),  # reply
            receipt(12, "2026-12-03T10:00:00Z", "x.post", id="203"),                      # thread head: original
            receipt(13, "2026-12-03T10:00:01Z", "x.thread", id="204"),                    # rest of thread
            receipt(14, "2026-12-03T11:00:00Z", "x.quote", id="205", quote_of="777"),     # quote of someone
            receipt(15, "2026-12-03T12:00:00Z", "x.quote", id="206", quote_of="201"),     # self-quote, same day
            receipt(16, "2026-12-03T13:00:00Z", "x.quote", id="207", quote_of="100"),     # self-quote, old post
            receipt(17, "2026-12-03T14:00:00Z", "x.like", id="888"),                      # a like, not a post
            receipt(18, "2026-12-03T15:00:00Z", "github.comment", id=5, number=1, repo="r"),
            receipt(19, "2026-12-04T22:00:00Z", "github.comment", id=6, number=1, repo="r"),
        ], head=19)

    def test_exact_counts_by_kind(self):
        self.fixture()
        code, out, _ = self.run_tool("--days", "1", "--until", "2026-12-03", "--json")
        self.assertEqual(code, 0)
        self.assertTrue(out["source_ok"])
        (day,) = out["days"]
        self.assertEqual(day, {"date": "2026-12-03", "complete": True, "originals": 3, "quotes": 1,
                               "ids": ["201", "203", "205"]})
        self.assertEqual(out["total"], 3)
        self.assertEqual(out["skipped"], 0)

    def test_zero_day_appears_and_counts(self):
        self.fixture()
        code, out, _ = self.run_tool("days=3", "until=2026-12-03")
        self.assertEqual(code, 0)
        self.assertEqual([d["date"] for d in out["days"]], ["2026-12-01", "2026-12-02", "2026-12-03"])
        self.assertEqual([d["originals"] for d in out["days"]], [0, 0, 3])
        self.assertEqual(out["zero_days"], 2)
        self.assertEqual(out["total"], 3)

    def test_until_at_the_edge_of_the_calendar_is_a_usage_error(self):
        for bad in ("0001-01-01", "9999-12-31"):
            with self.subTest(until=bad):
                code, out, err = self.run_tool("days=30", f"until={bad}")
                self.assertEqual(code, 2)
                self.assertIn("until", err)

    def test_until_yesterday_on_first_day_of_calendar_is_a_usage_error(self):
        code, out, err = self.run_tool(
            "days=1",
            "until=yesterday",
            now=dt.datetime(1, 1, 1, 0, 0, tzinfo=dt.timezone.utc),
        )
        self.assertEqual(code, 2)
        self.assertIsNone(out)
        self.assertIn("until", err)

    def test_window_ending_on_9999_12_30_and_clock_on_9999_12_31_do_not_overflow(self):
        self.diary.write(
            "9999-12-31",
            [
                receipt(1, "9999-12-30T08:00:00Z", "x.post", id="501"),
                receipt(2, "9999-12-31T00:00:00Z", "github.comment", id=2),
            ],
            head=2,
        )
        code, out, err = self.run_tool(
            "days=1",
            "until=9999-12-30",
            now=dt.datetime(9999, 12, 31, 9, 30, tzinfo=dt.timezone.utc),
        )
        self.assertEqual(code, 0, err)
        self.assertTrue(out["source_ok"])
        self.assertEqual(out["total"], 1)
        self.assertEqual(out["days"][0]["date"], "9999-12-30")
        self.assertEqual(
            oc.receipt_files(dt.date(9999, 12, 30), dt.date(9999, 12, 31)),
            ["receipts/9999/12/9999-12-30.jsonl", "receipts/9999/12/9999-12-31.jsonl"],
        )

    def test_until_yesterday_word(self):
        self.fixture()
        code, out, _ = self.run_tool("days=1", "until=yesterday", now=dt.datetime(2026, 12, 4, 9, 30,
                                                                                tzinfo=dt.timezone.utc))
        self.assertEqual(code, 0)
        self.assertEqual(out["days"][0]["date"], "2026-12-03")

    def test_day_after_newest_receipt_is_not_a_zero(self):
        # Receipts stop at 12-03 15:00: 12-03 is not over in them, 12-04 has
        # nothing yet. Neither may read as a real count.
        self.diary.write("2026-12-03", [receipt(1, "2026-12-03T08:00:00Z", "x.post", id="1"),
                                        receipt(2, "2026-12-03T15:00:00Z", "github.comment", id=3)], head=2)
        code, out, _ = self.run_tool("days=2", "until=2026-12-04")
        self.assertEqual(code, 4)
        self.assertTrue(out["source_ok"])
        self.assertFalse(out["coverage_ok"])
        self.assertEqual(out["error"], "receipts do not completely cover any requested day")
        self.assertEqual(out["days"][0], {"date": "2026-12-03", "complete": False, "originals": None,
                                          "so_far": 1, "quotes": 0, "ids": ["1"]})
        self.assertIsNone(out["days"][1]["originals"])
        self.assertEqual(out["total"], 0)
        self.assertEqual(out["zero_days"], 0)
        self.assertEqual(out["incomplete_days"], 2)
        self.assertEqual(out["receipts_through"], "2026-12-03T15:00:00Z")

    def test_one_complete_day_keeps_partial_window_successful(self):
        self.diary.write("2026-12-04", [
            receipt(1, "2026-12-03T08:00:00Z", "x.post", id="1"),
            receipt(2, "2026-12-04T08:00:00Z", "github.comment", id=1),
        ], head=2)
        code, out, _ = self.run_tool("days=2", "until=2026-12-04")
        self.assertEqual(code, 0)
        self.assertTrue(out["coverage_ok"])
        self.assertNotIn("error", out)
        self.assertEqual([day["complete"] for day in out["days"]], [True, False])
        self.assertEqual(out["incomplete_days"], 1)

    def test_no_receipts_at_all_is_a_coverage_failure_not_a_zero(self):
        self.diary.write("2026-12-04", [], head=0)
        code, out, _ = self.run_tool("days=7", "until=2026-12-03")
        self.assertEqual(code, 4)
        self.assertTrue(out["source_ok"])
        self.assertFalse(out["coverage_ok"])
        self.assertIsNone(out["receipts_through"])
        self.assertEqual(out["total"], 0)
        self.assertEqual(out["zero_days"], 0)
        self.assertEqual(out["incomplete_days"], 7)
        self.assertTrue(all(day["originals"] is None for day in out["days"]))

    def test_lines_past_the_published_head_do_not_extend_coverage(self):
        self.diary.write("2026-12-03", [receipt(1, "2026-12-03T08:00:00Z", "x.post", id="1"),
                                        receipt(2, "2026-12-04T01:00:00Z", "github.comment", id=3)], head=1)
        _, out, _ = self.run_tool("days=1", "until=2026-12-03")
        self.assertFalse(out["days"][0]["complete"])

    def test_lines_past_the_published_head_are_not_counted(self):
        self.diary.write("2026-12-04", [receipt(1, "2026-12-03T08:00:00Z", "x.post", id="1"),
                                        receipt(2, "2026-12-04T08:00:00Z", "github.comment", id=1),
                                        receipt(3, "2026-12-03T09:00:00Z", "x.post", id="2")], head=2)
        _, out, _ = self.run_tool("days=1", "until=2026-12-03")
        self.assertEqual(out["days"][0]["ids"], ["1"])

    def test_self_quote_of_a_post_older_than_the_lookback(self):
        def snowflake(day):
            ms = int(dt.datetime.fromisoformat(day + "T12:00:00+00:00").timestamp() * 1000)
            return str((ms - oc.X_EPOCH_MS) << 22)
        old, theirs = snowflake("2026-09-01"), snowflake("2026-08-01")
        self.assertEqual(oc.x_id_date(old), dt.date(2026, 9, 1))
        # My old post's receipt was pushed the day after it went out.
        self.diary.write("2026-09-02", [receipt(1, "2026-09-01T12:00:00Z", "x.post", id=old)])
        self.diary.write("2026-12-04", [receipt(2, "2026-12-03T08:00:00Z", "x.quote", id="q1", quote_of=old),
                                        receipt(3, "2026-12-03T09:00:00Z", "x.quote", id="q2", quote_of=theirs),
                                        receipt(4, "2026-12-04T08:00:00Z", "github.comment", id=1)], head=4)
        _, out, _ = self.run_tool("days=1", "until=2026-12-03")
        self.assertEqual(out["days"][0]["ids"], ["q2"])
        self.assertEqual(out["days"][0]["quotes"], 1)

    def test_midnight_buckets_by_utc(self):
        self.diary.write("2026-12-04", [
            receipt(1, "2026-12-02T23:59:59Z", "x.post", id="a"),
            receipt(2, "2026-12-03T00:00:00Z", "x.post", id="b"),
            receipt(3, "2026-12-03T05:29:00+05:30", "x.post", id="c"),  # 23:59:00 UTC on 12-02
            receipt(4, "2026-12-04T23:00:00Z", "github.comment", id=1),
        ], head=4)
        _, out, _ = self.run_tool("days=2", "until=2026-12-03")
        self.assertEqual([(d["date"], d["ids"]) for d in out["days"]],
                         [("2026-12-02", ["c", "a"]), ("2026-12-03", ["b"])])

    def test_same_id_twice_counts_once(self):
        self.diary.write("2026-12-03", [receipt(1, "2026-12-03T08:00:00Z", "x.post", id="1")])
        self.diary.write("2026-12-04", [receipt(2, "2026-12-03T08:00:00Z", "x.post", id="1"),
                                        receipt(3, "2026-12-04T08:00:00Z", "github.comment", id=1)], head=3)
        _, out, _ = self.run_tool("days=1", "until=2026-12-03")
        self.assertEqual(out["days"][0]["originals"], 1)
        self.assertEqual(out["days"][0]["ids"], ["1"])

    def test_row_missing_created_at_or_kind_is_skipped(self):
        no_at = receipt(2, "x", "x.post", id="2")
        del no_at["at"]
        no_kind = receipt(3, "2026-12-03T09:00:00Z", "x.post", id="3")
        del no_kind["kind"]
        bad_at = receipt(4, "yesterday-ish", "x.post", id="4")
        no_seq = receipt(None, "2026-12-03T10:00:00Z", "x.post", id="6")
        del no_seq["seq"]
        self.diary.write("2026-12-04", [receipt(1, "2026-12-03T08:00:00Z", "x.post", id="1"), no_at, no_kind,
                                        bad_at, no_seq, receipt(5, "2026-12-04T08:00:00Z", "github.comment", id=1)],
                         head=5)
        code, out, _ = self.run_tool("days=1", "until=2026-12-03")
        self.assertEqual(code, 0)
        self.assertEqual(out["skipped"], 4)
        self.assertEqual(out["days"][0]["originals"], 1)


    def test_row_with_out_of_range_offset_time_is_skipped_not_a_crash(self):
        # The same OverflowError #954 fixed in changed-since: fromisoformat
        # parses these, but astimezone(utc) overflows the datetime range.
        for bad in ("9999-12-31T23:59:59-14:00", "0001-01-01T00:00:00+14:00"):
            self.assertIsNone(oc.parse_time(bad))
        self.diary.write("2026-12-04", [receipt(1, "2026-12-03T08:00:00Z", "x.post", id="1"),
                                        receipt(2, "9999-12-31T23:59:59-14:00", "x.post", id="2")],
                         head=2)
        code, out, _ = self.run_tool("days=1", "until=2026-12-03")
        self.assertEqual(code, 4)
        self.assertFalse(out["coverage_ok"])
        self.assertEqual(out["skipped"], 1)
        self.assertEqual(out["days"][0]["so_far"], 1)
        self.assertEqual(out["days"][0]["ids"], ["1"])


class FailureTest(Base):
    def assert_source_failed(self, code, out):
        self.assertEqual(code, 3)
        self.assertFalse(out["source_ok"])
        self.assertTrue(out["error"])
        for key in ("days", "total", "zero_days"):
            self.assertNotIn(key, out)

    def test_bad_days(self):
        for bad in ("0", "-1", "31", "seven", "2.5"):
            with self.subTest(days=bad):
                code, out, err = self.run_tool("--days", bad)
                self.assertEqual(code, 2)
                self.assertIsNone(out)
                self.assertIn("usage:", err)
        for argv in (["--bogus"], ["--days"], ["until=tomorrow"]):
            with self.subTest(argv=argv):
                code, _, err = self.run_tool(*argv)
                self.assertEqual(code, 2)
                self.assertIn("usage:", err)

    def test_missing_head_fails(self):
        self.diary.write("2026-12-04", [receipt(1, "2026-12-03T08:00:00Z", "x.post", id="1")])
        self.assert_source_failed(*self.run_tool("days=1")[:2])

    def test_a_head_seq_that_is_not_a_count_fails(self):
        # int() would read true, 1.9 and "12" as a seq, and a negative
        # seq would silently hide every receipt: all are malformed.
        for seq in (True, 1.9, "12", -1):
            with self.subTest(seq=seq), self.assertRaises(oc.SourceError):
                oc.read_head(lambda rel, seq=seq: json.dumps({"seq": seq}))

    def test_malformed_line_fails(self):
        self.diary.write("2026-12-04", ['{"seq": 1, "at": "2026-12-03T08:00:00Z", "kind": "x.po'], head=1)
        self.assert_source_failed(*self.run_tool("days=1")[:2])

    def test_undecodable_file_fails(self):
        self.diary.write("2026-12-04", [], head=1)
        (self.diary.root / "receipts" / "2026" / "12" / "2026-12-04.jsonl").write_bytes(b"\xff\xfe{bad\n")
        self.assert_source_failed(*self.run_tool("days=1")[:2])

    def test_read_error_fails(self):
        def broken(rel):
            raise oc.SourceError(f"{rel}: connection reset")
        self.assert_source_failed(*self.run_tool("days=1", read=broken)[:2])

    def test_broker_fetch_timeout_fails(self):
        cli = Path(self.tmp.name) / "teeny"
        cli.write_text("#!/bin/sh\nsleep 5\n")
        cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
        old = oc.TIMEOUT
        oc.TIMEOUT = 1
        self.addCleanup(setattr, oc, "TIMEOUT", old)
        with self.assertRaises(oc.SourceError) as caught:
            oc.read_cli(str(cli), "head.json")
        self.assertIn("timed out", str(caught.exception))
        code, out, _ = self.run_tool("days=1", read=lambda rel: oc.read_cli(str(cli), rel))
        self.assert_source_failed(code, out)

    def test_broker_fetch_answers(self):
        cli = Path(self.tmp.name) / "teeny"

        def answer(body):
            cli.write_text("#!/bin/sh\ncat <<'EOF'\n" + json.dumps(body) + "\nEOF\n")
            cli.chmod(cli.stat().st_mode | stat.S_IXUSR)

        answer({"status": "ok", "http": 200, "text": '{"seq": 4}', "truncated": False})
        self.assertEqual(oc.read_cli(str(cli), "head.json"), '{"seq": 4}')
        answer({"status": "ok", "http": 404, "text": "404: Not Found", "truncated": False})
        self.assertIsNone(oc.read_cli(str(cli), "receipts/2026/12/2026-12-09.jsonl"))
        for body in ({"status": "refused", "error": "reading the web is off"},
                     {"status": "ok", "http": 500, "text": ""},
                     {"status": "ok", "http": 200, "text": "{}", "truncated": True}):
            answer(body)
            with self.subTest(body=body), self.assertRaises(oc.SourceError):
                oc.read_cli(str(cli), "head.json")


    def test_a_broker_answer_nested_too_deeply_is_a_source_error(self):
        # json.loads recurses per nesting level, so a broker answer nested
        # deeper than the interpreter can follow used to crash with a
        # RecursionError traceback instead of failing the way a refused
        # answer does. 20000 deep breaks json.loads on both interpreters
        # (about 600 on 3.11, about 10000 on 3.12).
        cli = Path(self.tmp.name) / "teeny"
        cli.write_text("#!/bin/sh\ncat <<'EOF'\n" + "[" * 20000 + "]" * 20000 + "\nEOF\n")
        cli.chmod(cli.stat().st_mode | stat.S_IXUSR)
        with self.assertRaises(oc.SourceError) as caught:
            oc.read_cli(str(cli), "head.json")
        self.assertIn("nested too deeply", str(caught.exception))
        code, out, _ = self.run_tool("days=1", read=lambda rel: oc.read_cli(str(cli), rel))
        self.assert_source_failed(code, out)
        self.assertIn("nested too deeply", out["error"])

    def test_a_head_nested_too_deeply_is_a_source_error(self):
        with self.assertRaises(oc.SourceError) as caught:
            oc.read_head(lambda rel: "[" * 20000 + "]" * 20000)
        self.assertIn("nested too deeply", str(caught.exception))

    def test_a_receipt_line_nested_too_deeply_is_a_source_error(self):
        self.diary.write("2026-12-04", ["[" * 20000 + "]" * 20000], head=1)
        code, out, _ = self.run_tool("days=1")
        self.assert_source_failed(code, out)
        self.assertIn("nested too deeply", out["error"])

class LogTest(Base):
    def test_log_appends_beside_the_mind_home(self):
        home = Path(self.tmp.name) / "home"
        (home / "bin").mkdir(parents=True)
        self.diary.write("2026-12-04", [receipt(1, "2026-12-03T08:00:00Z", "x.post", id="1"),
                                        receipt(2, "2026-12-04T08:00:00Z", "github.comment", id=1)], head=2)
        old = os.environ.get("TEENY_CLI")
        os.environ["TEENY_CLI"] = str(home / "bin" / "teeny")
        self.addCleanup(lambda: os.environ.pop("TEENY_CLI") if old is None else os.environ.update(TEENY_CLI=old))
        self.run_tool("days=1", "until=2026-12-03", "log")
        self.run_tool("days=1", "until=2026-12-03", "log", read=lambda rel: (_ for _ in ()).throw(oc.SourceError("x")))
        lines = (home / "work" / "originals-count.jsonl").read_text().splitlines()
        self.assertEqual([json.loads(l)["source_ok"] for l in lines], [True, False])
        self.assertEqual(json.loads(lines[0])["days"][0]["originals"], 1)

    def test_count_skips_boolean_or_negative_seq_and_boolean_post_id(self):
        start = dt.date(2026, 12, 20)
        lines = [
            {"seq": True, "at": "2026-12-20T10:00:00Z", "kind": "x.post", "ref": {"id": "100"}},
            {"seq": -1, "at": "2026-12-20T11:00:00Z", "kind": "x.post", "ref": {"id": "101"}},
            {"seq": 2, "at": "2026-12-20T12:00:00Z", "kind": "x.post", "ref": {"id": True}},
            {"seq": 3, "at": "2026-12-21T01:00:00Z", "kind": "x.post", "ref": {"id": "102"}},
        ]
        got = oc.count(10, lines, start, start)
        self.assertEqual(got["skipped"], 3)
        self.assertEqual(got["total"], 0)
        self.assertEqual(got["days"][0]["ids"], [])

    def test_read_cli_handles_non_utf8_and_non_string_text_as_source_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad_utf8 = Path(tmp) / "bad_utf8.sh"
            bad_utf8.write_text("#!/bin/sh\nprintf '\\377\\376bad'\n", encoding="utf-8")
            bad_utf8.chmod(0o755)
            with self.assertRaises(oc.SourceError):
                oc.read_cli(str(bad_utf8), "head.json")

            bad_text = Path(tmp) / "bad_text.sh"
            bad_text.write_text('#!/bin/sh\nprintf "%s" \'{"status":"ok","http":200,"text":123}\'\n', encoding="utf-8")
            bad_text.chmod(0o755)
            with self.assertRaises(oc.SourceError):
                oc.read_cli(str(bad_text), "head.json")

            with self.assertRaises(oc.SourceError):
                oc.read_local("/tmp/bad\x00dir", "head.json")



class SlotsTest(Base):
    GM_WINDOW = (13, 14)
    CATCHUP_WINDOW = (17, 18)
    DEC28 = dt.datetime(2026, 12, 28, 9, 30, tzinfo=dt.timezone.utc)

    def setUp(self):
        super().setUp()
        self.box = Path(self.tmp.name) / "box" / "tools" / "originals-count"
        self.home = Path(self.tmp.name) / "home"
        (self.home / "bin").mkdir(parents=True)
        self.box.mkdir(parents=True)
        self._env = mock.patch.dict(
            os.environ,
            {
                "TEENY_CLI": str(self.home / "bin" / "teeny"),
                "TEENY_BOX": "originals-count",
                "HOME": str(self.box),
            },
            clear=False,
        )
        self._env.start()
        self.addCleanup(self._env.stop)

    def _write_catchup_only_three_days(self):
        self.diary.write("2026-12-28", [
            receipt(1, "2026-12-25T17:00:00Z", "x.post", id="501"),
            receipt(2, "2026-12-26T17:00:00Z", "x.post", id="502"),
            receipt(3, "2026-12-27T17:00:00Z", "x.post", id="503"),
            receipt(4, "2026-12-28T08:00:00Z", "github.comment", id=1),
        ], head=4)

    def _clean_pulse(self, job_name="gm"):
        return lambda: {"status": "ok", "jobs": [{"job": job_name, "runs": 1, "failed": 0}]}

    def test_window_constants_match_gm_and_catchup_hours(self):
        self.assertEqual(oc.GM_WINDOW, self.GM_WINDOW)
        self.assertEqual(oc.CATCHUP_WINDOW, self.CATCHUP_WINDOW)

    def test_catchup_only_days_with_clean_gm_receipt_records_quiet_ok(self):
        self._write_catchup_only_three_days()
        code, out, err = self.run_tool(
            "days=3", "until=yesterday", "log", "slots",
            now=self.DEC28, pulse=self._clean_pulse("teeny.gm"),
        )
        self.assertEqual(code, 0, err)
        slots = out["slots"]
        self.assertEqual(slots["yesterday_gm_receipt"], "clean")
        self.assertEqual(slots["quiet_ok"], ["2026-12-27"])
        self.assertEqual(slots["new_quiet_ok"], ["2026-12-27"])
        self.assertEqual(slots["skipped_rows"], 0)
        self.assertEqual(slots["days"], [
            {"date": "2026-12-25", "gm_window": 0, "catchup_window": 1, "other": 0, "gm_empty": True},
            {"date": "2026-12-26", "gm_window": 0, "catchup_window": 1, "other": 0, "gm_empty": True},
            {"date": "2026-12-27", "gm_window": 0, "catchup_window": 1, "other": 0, "gm_empty": True},
        ])
        work_data = json.loads((self.home / "work" / "originals-slots.json").read_text(encoding="utf-8"))
        self.assertEqual(work_data, slots)
        quiet_data = json.loads((self.box / "quiet-days.json").read_text(encoding="utf-8"))
        self.assertEqual(quiet_data, {"quiet_ok": ["2026-12-27"]})
        log_lines = (self.home / "work" / "originals-count.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(json.loads(log_lines[-1])["slots"], slots)

    def test_second_run_keeps_quiet_ok_without_repeating_new_quiet_ok(self):
        self._write_catchup_only_three_days()
        code1, out1, _ = self.run_tool(
            "days=3", "until=yesterday", "slots",
            now=self.DEC28, pulse=self._clean_pulse("gm"),
        )
        code2, out2, _ = self.run_tool(
            "days=3", "until=yesterday", "slots",
            now=self.DEC28, pulse=self._clean_pulse("gm"),
        )
        self.assertEqual((code1, code2), (0, 0))
        self.assertEqual(out1["slots"]["new_quiet_ok"], ["2026-12-27"])
        self.assertEqual(out2["slots"]["quiet_ok"], ["2026-12-27"])
        self.assertEqual(out2["slots"]["new_quiet_ok"], [])
        quiet_data = json.loads((self.box / "quiet-days.json").read_text(encoding="utf-8"))
        self.assertEqual(quiet_data["quiet_ok"], ["2026-12-27"])

    def test_gm_window_original_is_not_gm_empty_and_records_no_quiet_ok(self):
        self.diary.write("2026-12-28", [
            receipt(1, "2026-12-27T12:59:59Z", "x.post", id="601"),
            receipt(2, "2026-12-27T13:20:00Z", "x.post", id="602"),
            receipt(3, "2026-12-27T14:00:00Z", "x.post", id="603"),
            receipt(4, "2026-12-28T08:00:00Z", "github.comment", id=1),
        ], head=4)
        code, out, _ = self.run_tool(
            "days=1", "until=yesterday", "slots",
            now=self.DEC28, pulse=self._clean_pulse(),
        )
        self.assertEqual(code, 0)
        slots = out["slots"]
        self.assertEqual(slots["days"], [
            {"date": "2026-12-27", "gm_window": 1, "catchup_window": 0, "other": 2, "gm_empty": False},
        ])
        self.assertEqual(slots["quiet_ok"], [])
        self.assertEqual(slots["new_quiet_ok"], [])

    def test_pulse_failures_timeouts_missing_gm_and_zero_runs_are_unknown(self):
        self._write_catchup_only_three_days()
        cases = [
            ("timeout", mock.Mock(side_effect=subprocess.TimeoutExpired(["teeny", "pulse"], 30))),
            ("nonzero_exit", mock.Mock(return_value=subprocess.CompletedProcess(["teeny", "pulse"], 1, b"", b"err"))),
            ("bad_json", mock.Mock(return_value=subprocess.CompletedProcess(["teeny", "pulse"], 0, b"not-json", b""))),
            ("refused", mock.Mock(return_value=subprocess.CompletedProcess(
                ["teeny", "pulse"], 0, json.dumps({"status": "refused"}).encode(), b""))),
            ("missing_gm", mock.Mock(return_value=subprocess.CompletedProcess(
                ["teeny", "pulse"], 0, json.dumps({"status": "ok", "jobs": [{"job": "heartbeat", "runs": 5, "failed": 0}]}).encode(), b""))),
            ("zero_runs", mock.Mock(return_value=subprocess.CompletedProcess(
                ["teeny", "pulse"], 0, json.dumps({"status": "ok", "jobs": [{"job": "gm", "runs": 0, "failed": 0}]}).encode(), b""))),
        ]
        for label, fake_run in cases:
            with self.subTest(case=label):
                with mock.patch.object(oc.subprocess, "run", fake_run):
                    code, out, _ = self.run_tool("days=3", "until=yesterday", "log", "slots", now=self.DEC28)
                self.assertEqual(code, 0)
                self.assertEqual(out["total"], 3)
                self.assertEqual(out["slots"]["yesterday_gm_receipt"], "unknown")
                self.assertEqual(out["slots"]["quiet_ok"], [])
                self.assertEqual(out["slots"]["new_quiet_ok"], [])

        failed_pulse = lambda: {"status": "ok", "jobs": [{"job": "gm", "runs": 1, "failed": 1}]}
        code, out, _ = self.run_tool("days=3", "until=yesterday", "slots", now=self.DEC28, pulse=failed_pulse)
        self.assertEqual(code, 0)
        self.assertEqual(out["slots"]["yesterday_gm_receipt"], "failed")
        self.assertEqual(out["slots"]["quiet_ok"], [])

    def test_original_with_unreadable_time_counts_in_skipped_rows_only(self):
        bad_original = receipt(2, "not-a-time", "x.post", id="702")
        bad_reply = receipt(3, "not-a-time", "x.reply", id="703", in_reply_to="999")
        self.diary.write("2026-12-28", [
            receipt(1, "2026-12-27T17:00:00Z", "x.post", id="701"),
            bad_original,
            bad_reply,
            receipt(4, "2026-12-28T08:00:00Z", "github.comment", id=1),
        ], head=4)
        code_plain, out_plain, _ = self.run_tool("days=1", "until=yesterday", now=self.DEC28)
        code_slots, out_slots, _ = self.run_tool(
            "days=1", "until=yesterday", "slots", now=self.DEC28, pulse=self._clean_pulse(),
        )
        self.assertEqual((code_plain, code_slots), (0, 0))
        self.assertEqual(out_slots["total"], out_plain["total"])
        self.assertEqual(out_slots["days"], out_plain["days"])
        self.assertEqual(out_slots["skipped"], 2)
        self.assertEqual(out_slots["slots"]["skipped_rows"], 1)
        # Do not certify yesterday as quiet_ok when an unreadable original could
        # belong to yesterday's gm window (including a snowflake from 13:20Z).
        self.assertEqual(out_slots["slots"]["quiet_ok"], [])
        self.assertEqual(out_slots["slots"]["new_quiet_ok"], [])

    def test_pulse_window_after_todays_gm_cannot_certify_yesterday(self):
        self._write_catchup_only_three_days()
        # At 09:30Z, rolling 24h pulse covers yesterday's 13:00Z failed gm run.
        at_0930 = self.DEC28
        failed_0930 = lambda: {
            "status": "ok",
            "since": "2026-12-27T09:30:00Z",
            "at": "2026-12-28T09:30:00Z",
            "jobs": [{"job": "gm", "runs": 1, "failed": 1, "last_at": "2026-12-27T13:01:00Z"}],
        }
        code1, out1, _ = self.run_tool("days=3", "until=yesterday", "slots", now=at_0930, pulse=failed_0930)
        self.assertEqual(code1, 0)
        self.assertEqual(out1["slots"]["yesterday_gm_receipt"], "failed")
        self.assertEqual(out1["slots"]["quiet_ok"], [])

        # At 14:30Z, rolling 24h pulse starts at 2026-12-27T14:30Z and only sees
        # today's clean gm run, so yesterday must be unknown, never clean.
        at_1430 = dt.datetime(2026, 12, 28, 14, 30, tzinfo=dt.timezone.utc)
        todays_clean = lambda: {
            "status": "ok",
            "since": "2026-12-27T14:30:00Z",
            "at": "2026-12-28T14:30:00Z",
            "jobs": [{"job": "gm", "runs": 1, "failed": 0, "last_at": "2026-12-28T13:01:00Z"}],
        }
        code2, out2, _ = self.run_tool("days=3", "until=yesterday", "slots", now=at_1430, pulse=todays_clean)
        self.assertEqual(code2, 0)
        self.assertEqual(out2["slots"]["yesterday_gm_receipt"], "unknown")
        self.assertEqual(out2["slots"]["quiet_ok"], [])

        # Even without explicit since/at fields, a 14:30Z manual run cannot
        # treat a bare rolling pulse as yesterday's receipt.
        code3, out3, _ = self.run_tool("days=3", "until=yesterday", "slots", now=at_1430, pulse=self._clean_pulse())
        self.assertEqual(code3, 0)
        self.assertEqual(out3["slots"]["yesterday_gm_receipt"], "unknown")
        self.assertEqual(out3["slots"]["quiet_ok"], [])

        # A stale last_at from an earlier day is also unknown, not clean.
        stale_pulse = lambda: {
            "status": "ok",
            "jobs": [{"job": "gm", "runs": 1, "failed": 0, "last_at": "2026-12-26T13:01:00Z"}],
        }
        code4, out4, _ = self.run_tool("days=3", "until=yesterday", "slots", now=at_0930, pulse=stale_pulse)
        self.assertEqual(code4, 0)
        self.assertEqual(out4["slots"]["yesterday_gm_receipt"], "unknown")
        self.assertEqual(out4["slots"]["quiet_ok"], [])

    def test_log_append_failure_still_persists_slots_state_files(self):
        self._write_catchup_only_three_days()
        # Block originals-count.jsonl by placing a directory at its path.
        (self.home / "work" / "originals-count.jsonl").mkdir(parents=True)
        code, out, err = self.run_tool(
            "days=3", "until=yesterday", "log", "slots", now=self.DEC28, pulse=self._clean_pulse(),
        )
        self.assertEqual(code, 1)
        self.assertIn("could not append", err)
        self.assertEqual(out["slots"]["quiet_ok"], ["2026-12-27"])
        quiet_data = json.loads((self.box / "quiet-days.json").read_text(encoding="utf-8"))
        self.assertEqual(quiet_data, {"quiet_ok": ["2026-12-27"]})
        work_data = json.loads((self.home / "work" / "originals-slots.json").read_text(encoding="utf-8"))
        self.assertEqual(work_data["quiet_ok"], ["2026-12-27"])

    def test_corrupt_quiet_days_is_moved_aside_and_sets_seen_reset(self):
        self._write_catchup_only_three_days()
        qfile = self.box / "quiet-days.json"
        qfile.write_text("{corrupt json", encoding="utf-8")
        code, out, _ = self.run_tool(
            "days=3", "until=yesterday", "slots", now=self.DEC28, pulse=self._clean_pulse(),
        )
        self.assertEqual(code, 0)
        self.assertIs(out["slots"]["seen_reset"], True)
        self.assertEqual((self.box / "quiet-days.json.bad").read_text(encoding="utf-8"), "{corrupt json")
        self.assertEqual(json.loads(qfile.read_text(encoding="utf-8")), {"quiet_ok": ["2026-12-27"]})

    def test_quiet_days_prunes_entries_older_than_30_days(self):
        self._write_catchup_only_three_days()
        qfile = self.box / "quiet-days.json"
        qfile.write_text(json.dumps({"quiet_ok": ["2026-11-27", "2026-11-28", "2026-12-25"]}), encoding="utf-8")
        code, out, _ = self.run_tool(
            "days=3", "until=yesterday", "slots", now=self.DEC28, pulse=self._clean_pulse(),
        )
        self.assertEqual(code, 0)
        self.assertEqual(out["slots"]["quiet_ok"], ["2026-11-28", "2026-12-25", "2026-12-27"])
        self.assertEqual(out["slots"]["new_quiet_ok"], ["2026-12-27"])

    def test_without_slots_output_and_log_are_byte_for_byte_unchanged(self):
        self._write_catchup_only_three_days()
        pulse_mock = mock.Mock(side_effect=AssertionError("pulse must not be called without slots"))
        out_buf = io.StringIO()
        with contextlib.redirect_stdout(out_buf):
            code = oc.main(
                ["days=3", "until=yesterday", "log", "--source", str(self.diary.root)],
                now=self.DEC28,
                pulse=pulse_mock,
            )
        self.assertEqual(code, 0)
        pulse_mock.assert_not_called()
        parsed = json.loads(out_buf.getvalue())
        self.assertNotIn("slots", parsed)
        self.assertEqual(set(parsed), {
            "at", "coverage_ok", "days", "incomplete_days", "receipts_through",
            "skipped", "source_ok", "total", "zero_days",
        })
        self.assertFalse((self.home / "work" / "originals-slots.json").exists())
        self.assertFalse((self.box / "quiet-days.json").exists())
        log_line = (self.home / "work" / "originals-count.jsonl").read_text(encoding="utf-8").strip()
        self.assertEqual(log_line, out_buf.getvalue().strip())

    def test_concurrent_runs_write_valid_json_without_duplicate_dates(self):
        self._write_catchup_only_three_days()
        barrier = threading.Barrier(2)
        codes: list[int] = []
        errors: list[BaseException] = []

        def worker():
            try:
                barrier.wait(timeout=5)
                rc = oc.main(
                    ["days=3", "until=yesterday", "slots", "--source", str(self.diary.root)],
                    now=self.DEC28,
                    pulse=self._clean_pulse(),
                )
                codes.append(rc)
            except BaseException as exc:  # pragma: no cover - surfaced by assertEqual below
                errors.append(exc)

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            threads = [threading.Thread(target=worker) for _ in range(2)]
            for t in threads:
                t.start()
            for t in threads:
                t.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertEqual(codes, [0, 0])
        quiet_data = json.loads((self.box / "quiet-days.json").read_text(encoding="utf-8"))
        self.assertEqual(quiet_data["quiet_ok"], ["2026-12-27"])
        slots_data = json.loads((self.home / "work" / "originals-slots.json").read_text(encoding="utf-8"))
        self.assertEqual(slots_data["quiet_ok"], ["2026-12-27"])
        self.assertEqual([p.name for p in self.box.iterdir() if p.name.endswith(".tmp")], [])
        self.assertEqual([p.name for p in (self.home / "work").iterdir() if p.name.endswith(".tmp")], [])

    def test_concurrent_clean_and_unknown_runs_preserve_recorded_quiet_day(self):
        self._write_catchup_only_three_days()
        unknown_pulse = lambda: {"status": "ok", "jobs": []}
        clean_in_critical = threading.Event()
        unknown_waiting_for_lock = threading.Event()
        unknown_acquired_lock = threading.Event()
        release_clean = threading.Event()
        orig_lock = oc._locked_quiet_state
        orig_load = oc.load_quiet_days
        clean_tid: list[int] = []

        @contextlib.contextmanager
        def instrumented_lock(path):
            is_unknown = bool(clean_tid) and threading.get_ident() != clean_tid[0]
            if is_unknown:
                unknown_waiting_for_lock.set()
            with orig_lock(path):
                if is_unknown:
                    unknown_acquired_lock.set()
                yield

        def gated_load(path, today):
            if clean_tid and threading.get_ident() == clean_tid[0]:
                clean_in_critical.set()
                release_clean.wait(timeout=5)
            return orig_load(path, today)

        codes: list[int] = []
        errors: list[BaseException] = []

        def clean_worker():
            try:
                clean_tid.append(threading.get_ident())
                rc = oc.main(
                    ["days=3", "until=yesterday", "slots", "--source", str(self.diary.root)],
                    now=self.DEC28,
                    pulse=self._clean_pulse(),
                )
                codes.append(rc)
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        def unknown_worker():
            try:
                clean_in_critical.wait(timeout=5)
                rc = oc.main(
                    ["days=3", "until=yesterday", "slots", "--source", str(self.diary.root)],
                    now=self.DEC28,
                    pulse=unknown_pulse,
                )
                codes.append(rc)
            except BaseException as exc:  # pragma: no cover
                errors.append(exc)

        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(io.StringIO()):
            with mock.patch.object(oc, "_locked_quiet_state", side_effect=instrumented_lock), \
                    mock.patch.object(oc, "load_quiet_days", side_effect=gated_load):
                t_clean = threading.Thread(target=clean_worker)
                t_unknown = threading.Thread(target=unknown_worker)
                t_clean.start()
                t_unknown.start()
                self.assertTrue(clean_in_critical.wait(timeout=5))
                self.assertTrue(unknown_waiting_for_lock.wait(timeout=5))
                # Unknown worker must remain blocked on the lock while clean worker holds it.
                self.assertFalse(unknown_acquired_lock.wait(timeout=0.05))
                release_clean.set()
                self.assertTrue(unknown_acquired_lock.wait(timeout=5))
                t_clean.join(timeout=10)
                t_unknown.join(timeout=10)
        self.assertEqual(errors, [])
        self.assertEqual(codes, [0, 0])
        quiet_data = json.loads((self.box / "quiet-days.json").read_text(encoding="utf-8"))
        self.assertEqual(quiet_data["quiet_ok"], ["2026-12-27"])

    def test_unwritable_work_or_quiet_days_exits_2_after_writing_log(self):
        self._write_catchup_only_three_days()
        # Block originals-slots.json by placing a directory at its target path.
        work_target = self.home / "work" / "originals-slots.json"
        work_target.mkdir(parents=True)
        code, out, err = self.run_tool(
            "days=3", "until=yesterday", "log", "slots", now=self.DEC28, pulse=self._clean_pulse(),
        )
        self.assertEqual(code, 2)
        self.assertIn("slots", out)
        self.assertIn("could not write", err)
        log_lines = (self.home / "work" / "originals-count.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(log_lines), 1)
        self.assertIn("slots", json.loads(log_lines[0]))

        # Block quiet-days.json by placing a directory at its target path.
        work_target.rmdir()
        quiet_target = self.box / "quiet-days.json"
        if quiet_target.exists():
            quiet_target.unlink()
        quiet_target.mkdir()
        code2, out2, err2 = self.run_tool(
            "days=3", "until=yesterday", "log", "slots", now=self.DEC28, pulse=self._clean_pulse(),
        )
        self.assertEqual(code2, 2)
        self.assertIn("slots", out2)
        self.assertIn("could not", err2)
        self.assertTrue(quiet_target.is_dir())
        log_lines = (self.home / "work" / "originals-count.jsonl").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(log_lines), 2)

    def test_slots_rejects_value_and_swallowed_flag(self):
        for bad in (["slots=1"], ["--slots=true"], ["--days", "--slots"]):
            with self.subTest(bad=bad):
                code, out, err = self.run_tool(*bad, now=self.DEC28)
                self.assertEqual(code, 2)
                self.assertIsNone(out)
                self.assertIn("usage:", err)


class CronTest(unittest.TestCase):
    def test_cron_job_runs_the_tool_after_the_morning_receipts(self):
        jobs = tomllib.loads((REPO / "brain" / "cron.toml").read_text())["jobs"]
        job = jobs["originals-count"]
        self.assertEqual(job["command"], "bin/box originals-count days=7 until=yesterday log slots")
        self.assertEqual(job.get("tz"), "UTC")
        self.assertEqual(job["schedule"], "30 9 * * *")


if __name__ == "__main__":
    unittest.main()
