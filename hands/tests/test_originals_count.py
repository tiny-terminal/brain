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
import tempfile
import tomllib
import unittest
from pathlib import Path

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

    def run_tool(self, *argv, now=NOW, read=None):
        out, err = io.StringIO(), io.StringIO()
        args = list(argv)
        if read is None and not any(a.startswith(("source", "--source")) for a in args):
            args += ["--source", str(self.diary.root)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = oc.main(args, now=now, read=read)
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



class CronTest(unittest.TestCase):
    def test_cron_job_runs_the_tool_after_the_morning_receipts(self):
        jobs = tomllib.loads((REPO / "brain" / "cron.toml").read_text())["jobs"]
        job = jobs["originals-count"]
        self.assertEqual(job["command"], "bin/box originals-count days=7 until=yesterday log")
        self.assertEqual(job.get("tz"), "UTC")
        self.assertEqual(job["schedule"], "30 9 * * *")

    def test_x_silence_cron_job_and_mind_prompt_line_exist(self):
        jobs = tomllib.loads((REPO / "brain" / "cron.toml").read_text())["jobs"]
        job = jobs["x-silence"]
        self.assertEqual(job["schedule"], "20 * * * *")
        self.assertEqual(job.get("tz"), "UTC")
        self.assertEqual(job.get("enabled", True), True)
        self.assertEqual(job["command"], "bin/box originals-count silence-hours=26")

        mind = (REPO / "brain" / "agents" / "mind.md").read_text(encoding="utf-8")
        expected_line = (
            'If `work/x-silence.json` says `"silent": true` and `"quiet_now": false`, '
            "I first read in pulse why my last gm, gm-catchup and night runs posted nothing, "
            "write one journal line naming that cause, and file one draft original; "
            "inside a paused lane I don't retry (m129)."
        )
        self.assertIn(expected_line, mind)


class SilenceModeTest(Base):
    def setUp(self):
        super().setUp()
        self.state = Path(self.tmp.name) / "state"
        self.home = self.state / "home"
        (self.home / "bin").mkdir(parents=True)
        self._saved_env = {
            k: os.environ.get(k)
            for k in ("TEENY_CLI", "TEENY_QUIET_HOURS", "CALENDAR_TZ", "ORIGINALS_COUNT_STATE_DIR", "TEENY_BOX")
        }
        os.environ["TEENY_CLI"] = str(self.home / "bin" / "teeny")
        os.environ["TEENY_QUIET_HOURS"] = "off"
        os.environ.pop("ORIGINALS_COUNT_STATE_DIR", None)
        os.environ.pop("TEENY_BOX", None)
        self.addCleanup(self._restore_env)

    def _restore_env(self):
        for k, v in self._saved_env.items():
            if v is None:
                os.environ.pop(k, None)
            else:
                os.environ[k] = v

    @property
    def silence_file(self) -> Path:
        return self.home / "work" / "x-silence.json"

    @property
    def state_file(self) -> Path:
        return self.state / "box" / "tools" / "originals-count" / "silence.json"

    def test_newest_original_30h_old_exits_10_and_sets_silent_true(self):
        # NOW is 2026-12-05T09:30:00Z; 30h earlier is 2026-12-04T03:30:00Z
        self.diary.write(
            "2026-12-04",
            [receipt(1, "2026-12-04T03:30:00Z", "x.post", id="101")],
            head=1,
        )
        code, out, err = self.run_tool("--silence-hours", "26")
        self.assertEqual(code, 10, err)
        self.assertEqual(
            out,
            {
                "checked_at": "2026-12-05T09:30:00Z",
                "last_original_at": "2026-12-04T03:30:00Z",
                "hours_since": 30.0,
                "silent": True,
                "since": "2026-12-05T09:30:00Z",
                "threshold_hours": 26,
                "quiet_now": False,
            },
        )
        self.assertEqual(json.loads(self.silence_file.read_text(encoding="utf-8")), out)

    def test_newest_original_2h_old_exits_0_and_sets_silent_false(self):
        self.diary.write(
            "2026-12-05",
            [receipt(1, "2026-12-05T07:30:00Z", "x.post", id="102")],
            head=1,
        )
        code, out, err = self.run_tool("silence-hours=26")
        self.assertEqual(code, 0, err)
        self.assertFalse(out["silent"])
        self.assertIsNone(out["since"])
        self.assertEqual(out["hours_since"], 2.0)
        self.assertEqual(out["last_original_at"], "2026-12-05T07:30:00Z")

    def test_replies_self_quotes_and_moltbook_writes_do_not_reset_silence(self):
        def snowflake(day):
            ms = int(dt.datetime.fromisoformat(day + "T12:00:00+00:00").timestamp() * 1000)
            return str((ms - oc.X_EPOCH_MS) << 22)

        very_old_mine = snowflake("2026-09-10")
        self.diary.write("2026-09-10", [receipt(1, "2026-09-10T12:00:00Z", "x.post", id=very_old_mine)])
        self.diary.write(
            "2026-12-05",
            [
                receipt(2, "2026-12-03T09:30:00Z", "x.post", id="200"),
                receipt(3, "2026-12-05T08:00:00Z", "x.reply", id="201", in_reply_to="999"),
                receipt(4, "2026-12-05T08:15:00Z", "x.quote", id="202", quote_of="200"),
                receipt(5, "2026-12-05T08:20:00Z", "x.quote", id="203", quote_of=very_old_mine),
                receipt(6, "2026-12-05T08:30:00Z", "moltbook.post", id="mb-1"),
            ],
            head=6,
        )
        code, out, _ = self.run_tool("--silence-hours", "26")
        self.assertEqual(code, 10)
        self.assertTrue(out["silent"])
        self.assertEqual(out["last_original_at"], "2026-12-03T09:30:00Z")
        self.assertEqual(out["hours_since"], 48.0)

    def test_since_stays_equal_across_silent_runs_and_clears_after_new_original(self):
        self.diary.write("2026-12-04", [receipt(1, "2026-12-04T03:30:00Z", "x.post", id="300")], head=1)
        t1 = dt.datetime(2026, 12, 5, 9, 20, tzinfo=dt.timezone.utc)
        t2 = dt.datetime(2026, 12, 5, 10, 20, tzinfo=dt.timezone.utc)
        code1, out1, _ = self.run_tool("--silence-hours", "26", now=t1)
        code2, out2, _ = self.run_tool("--silence-hours", "26", now=t2)
        self.assertEqual((code1, code2), (10, 10))
        self.assertEqual(out1["since"], "2026-12-05T09:20:00Z")
        self.assertEqual(out2["since"], "2026-12-05T09:20:00Z")

        # Now a new original appears (quote of someone else's post)
        self.diary.write(
            "2026-12-05",
            [receipt(2, "2026-12-05T11:00:00Z", "x.quote", id="301", quote_of="999999")],
            head=2,
        )
        t3 = dt.datetime(2026, 12, 5, 11, 20, tzinfo=dt.timezone.utc)
        code3, out3, _ = self.run_tool("--silence-hours", "26", now=t3)
        self.assertEqual(code3, 0)
        self.assertFalse(out3["silent"])
        self.assertIsNone(out3["since"])

        # Later it goes silent again and records a fresh since
        t4 = dt.datetime(2026, 12, 6, 15, 20, tzinfo=dt.timezone.utc)
        code4, out4, _ = self.run_tool("--silence-hours", "26", now=t4)
        self.assertEqual(code4, 10)
        self.assertEqual(out4["since"], "2026-12-06T15:20:00Z")

    def test_count_and_silence_share_newest_original_helper(self):
        rows = [
            receipt(1, "2026-12-03T08:00:00Z", "x.post", id="10"),
            receipt(2, "2026-12-03T11:00:00Z", "x.quote", id="11", quote_of="777"),
            receipt(3, "2026-12-03T12:00:00Z", "x.quote", id="12", quote_of="10"),
            receipt(4, "2026-12-03T13:00:00Z", "x.reply", id="13", in_reply_to="888"),
        ]
        self.assertEqual(
            oc.newest_original(rows, head_seq=4),
            dt.datetime(2026, 12, 3, 11, 0, tzinfo=dt.timezone.utc),
        )

    def test_receipts_read_failure_exits_3_and_leaves_files_untouched(self):
        self.silence_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        prior_silence = {"silent": True, "since": "2026-12-05T01:00:00Z"}
        prior_state = {"silent": True, "since": "2026-12-05T01:00:00Z", "last_original_at": None}
        self.silence_file.write_text(json.dumps(prior_silence), encoding="utf-8")
        self.state_file.write_text(json.dumps(prior_state), encoding="utf-8")

        def broken(_rel):
            raise oc.SourceError("timed out after 30 s")

        code, out, err = self.run_tool("--silence-hours", "26", read=broken)
        self.assertEqual(code, 3)
        self.assertIsNone(out)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertEqual(json.loads(self.silence_file.read_text(encoding="utf-8")), prior_silence)
        self.assertEqual(json.loads(self.state_file.read_text(encoding="utf-8")), prior_state)

    def test_no_originals_at_all_sets_null_last_original_and_exits_10(self):
        self.diary.write(
            "2026-12-05",
            [receipt(1, "2026-12-05T08:00:00Z", "x.reply", id="501", in_reply_to="900")],
            head=1,
        )
        code, out, _ = self.run_tool("--silence-hours", "26")
        self.assertEqual(code, 10)
        self.assertIsNone(out["last_original_at"])
        self.assertIsNone(out["hours_since"])
        self.assertTrue(out["silent"])
        self.assertEqual(out["since"], "2026-12-05T09:30:00Z")

    def test_corrupt_silence_json_rebuilds_from_current_run_with_one_stderr_line(self):
        self.state_file.parent.mkdir(parents=True, exist_ok=True)
        self.state_file.write_text("{not-json", encoding="utf-8")
        self.diary.write("2026-12-04", [receipt(1, "2026-12-04T03:30:00Z", "x.post", id="101")], head=1)
        code, out, err = self.run_tool("--silence-hours", "26")
        self.assertEqual(code, 10)
        self.assertEqual(out["since"], "2026-12-05T09:30:00Z")
        self.assertEqual(len(err.strip().splitlines()), 1)
        rebuilt = json.loads(self.state_file.read_text(encoding="utf-8"))
        self.assertTrue(rebuilt["silent"])
        self.assertEqual(rebuilt["since"], "2026-12-05T09:30:00Z")

    def test_unwritable_work_dir_exits_3_with_write_error_and_writes_nowhere_else(self):
        # Make state/home/work a regular file so makedirs/open inside it fails
        (self.home / "work").write_text("blocker", encoding="utf-8")
        self.diary.write("2026-12-04", [receipt(1, "2026-12-04T03:30:00Z", "x.post", id="101")], head=1)
        code, out, err = self.run_tool("--silence-hours", "26")
        self.assertEqual(code, 3)
        self.assertIsNone(out)
        self.assertEqual(json.loads(err.strip()), {"error": "write"})
        self.assertFalse(self.state_file.exists())

    def test_overlapping_runs_leave_complete_json_with_later_write_winning(self):
        self.diary.write("2026-12-04", [receipt(1, "2026-12-04T03:30:00Z", "x.post", id="101")], head=1)
        t1 = dt.datetime(2026, 12, 5, 9, 20, tzinfo=dt.timezone.utc)
        t2 = dt.datetime(2026, 12, 5, 9, 25, tzinfo=dt.timezone.utc)
        self.run_tool("--silence-hours", "26", now=t1)
        self.run_tool("--silence-hours", "26", now=t2)
        saved = json.loads(self.silence_file.read_text(encoding="utf-8"))
        self.assertEqual(saved["checked_at"], "2026-12-05T09:25:00Z")
        self.assertEqual(list(self.silence_file.parent.glob(".tmp-*")), [])

    def test_bad_silence_hours_arguments_exit_2_with_usage(self):
        for argv in (
            ["--silence-hours"],
            ["--silence-hours", "--json"],
            ["--silence-hours", "0"],
            ["--silence-hours", "-5"],
            ["--silence-hours", "nan"],
            ["--silence-hours", "inf"],
            ["--silence-hours", "abc"],
            ["silence-hours="],
            ["silence-hours=0"],
        ):
            with self.subTest(argv=argv):
                code, out, err = self.run_tool(*argv)
                self.assertEqual(code, 2)
                self.assertIsNone(out)
                self.assertIn("usage:", err)

    def test_quiet_hours_unset_malformed_and_valid_ranges(self):
        self.diary.write("2026-12-04", [receipt(1, "2026-12-04T03:30:00Z", "x.post", id="101")], head=1)
        os.environ["CALENDAR_TZ"] = "UTC"

        os.environ.pop("TEENY_QUIET_HOURS", None)
        code, out, err = self.run_tool("--silence-hours", "26")
        self.assertEqual(code, 10)
        self.assertTrue(out["silent"])
        self.assertFalse(out["quiet_now"])
        self.assertEqual(len(err.strip().splitlines()), 1)

        for bad in ("bogus", "25-3", "1-2-3", "-1-5"):
            with self.subTest(bad=bad):
                os.environ["TEENY_QUIET_HOURS"] = bad
                code, out, err = self.run_tool("--silence-hours", "26")
                self.assertEqual(code, 10)
                self.assertTrue(out["silent"])
                self.assertFalse(out["quiet_now"])
                self.assertEqual(len(err.strip().splitlines()), 1)

        # NOW is 09:30 UTC -> inside 8-11 UTC
        os.environ["TEENY_QUIET_HOURS"] = "8-11"
        code, out, err = self.run_tool("--silence-hours", "26")
        self.assertEqual(code, 10)
        self.assertTrue(out["silent"])
        self.assertTrue(out["quiet_now"])
        self.assertEqual(err, "")


if __name__ == "__main__":
    unittest.main()
