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

    def test_cron_job_checks_x_silence_hourly(self):
        jobs = tomllib.loads((REPO / "brain" / "cron.toml").read_text())["jobs"]
        job = jobs["x-silence"]
        self.assertEqual(job["command"], "bin/box originals-count silence-hours=26")
        self.assertEqual(job.get("tz"), "UTC")
        self.assertEqual(job["schedule"], "20 * * * *")

    def test_mind_prompt_acts_on_the_silence_flag(self):
        text = (REPO / "brain" / "agents" / "mind.md").read_text()
        self.assertIn(
            'If `work/x-silence.json` says `"silent": true` and `"quiet_now": false`, '
            'I first read in pulse why my last gm, gm-catchup and night runs posted nothing, '
            'write one journal line naming that cause, and file one draft original; '
            'inside a paused lane I don\'t retry (m129).',
            text,
        )


class SilenceTest(Base):
    def setUp(self):
        super().setUp()
        self.home = Path(self.tmp.name) / "home"
        (self.home / "bin").mkdir(parents=True)
        self.cli = self.home / "bin" / "teeny"
        saved = {k: os.environ.get(k) for k in ("HOME", "TEENY_CLI", "TEENY_QUIET_HOURS", "CALENDAR_TZ")}
        os.environ["HOME"] = str(self.home)
        os.environ["TEENY_CLI"] = str(self.cli)
        os.environ.pop("TEENY_QUIET_HOURS", None)
        os.environ.pop("CALENDAR_TZ", None)
        self.addCleanup(lambda: [os.environ.pop(k, None) if v is None else os.environ.update({k: v})
                                 for k, v in saved.items()])
        self.work = self.home / "work"
        self.state = self.home / "silence.json"

    def run_silence(self, *argv, now=NOW, read=None):
        out, err = io.StringIO(), io.StringIO()
        args = list(argv)
        if read is None and not any(a.startswith(("source", "--source")) for a in args):
            args += ["--source", str(self.diary.root)]
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = oc.main(args, now=now, read=read)
        text = out.getvalue().strip()
        return code, (json.loads(text) if text else None), err.getvalue()

    def original(self, hours_ago, *extra, now=NOW, post_id="9001"):
        at = now - dt.timedelta(hours=hours_ago)
        rows = [receipt(1, at.strftime("%Y-%m-%dT%H:%M:%SZ"), "x.post", id=post_id)]
        for seq, offset, kind, ref in extra:
            rows.append(receipt(seq, (now - dt.timedelta(hours=offset)).strftime("%Y-%m-%dT%H:%M:%SZ"), kind, **ref))
        self.diary.write(at.strftime("%Y-%m-%d"), rows, head=len(rows))
        return at

    def test_silent_when_newest_original_is_30_hours_old(self):
        at = self.original(30)
        os.environ["TEENY_QUIET_HOURS"] = "off"
        code, out, err = self.run_silence("--silence-hours", "26")
        self.assertEqual(code, 10, err)
        self.assertEqual(err, "")
        self.assertEqual(out["last_original_at"], at.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(out["hours_since"], 30.0)
        self.assertTrue(out["silent"])
        self.assertEqual(out["since"], NOW.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(out["threshold_hours"], 26)
        self.assertFalse(out["quiet_now"])
        self.assertEqual(json.loads((self.work / "x-silence.json").read_text()), out)
        self.assertEqual(json.loads(self.state.read_text())["since"], out["since"])

    def test_not_silent_when_newest_original_is_2_hours_old(self):
        at = self.original(2)
        os.environ["TEENY_QUIET_HOURS"] = "off"
        code, out, err = self.run_silence("silence-hours=26")
        self.assertEqual(code, 0, err)
        self.assertEqual(err, "")
        self.assertEqual(out["last_original_at"], at.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(out["hours_since"], 2.0)
        self.assertFalse(out["silent"])
        self.assertIsNone(out["since"])
        self.assertIsNone(json.loads(self.state.read_text())["since"])

    def test_replies_self_quotes_and_other_writes_do_not_reset_silence(self):
        at = self.original(30, (2, 2, "x.reply", {"id": "9002", "in_reply_to": "1"}),
                           (3, 2, "x.quote", {"id": "9003", "quote_of": "9001"}),
                           (4, 2, "x.thread", {"id": "9004"}),
                           (5, 2, "moltbook.post", {"id": "9005"}))
        os.environ["TEENY_QUIET_HOURS"] = "off"
        code, out, err = self.run_silence("--silence-hours", "26")
        self.assertEqual(code, 10, err)
        self.assertEqual(out["last_original_at"], at.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(out["hours_since"], 30.0)

    def test_since_stays_fixed_and_clears_after_a_new_original(self):
        self.original(30)
        os.environ["TEENY_QUIET_HOURS"] = "off"
        code, first, err = self.run_silence("--silence-hours", "26")
        self.assertEqual(code, 10, err)
        later = NOW + dt.timedelta(hours=1)
        code, second, err = self.run_silence("--silence-hours", "26", now=later)
        self.assertEqual(code, 10, err)
        self.assertEqual(second["since"], first["since"])
        newer = later + dt.timedelta(hours=1)
        self.original(2, now=newer, post_id="9002")
        code, third, err = self.run_silence("--silence-hours", "26", now=newer)
        self.assertEqual(code, 0, err)
        self.assertFalse(third["silent"])
        self.assertIsNone(third["since"])
        self.assertIsNone(json.loads(self.state.read_text())["since"])

    def test_count_and_silence_share_the_newest_original_rule(self):
        at = self.original(30, (2, 2, "x.quote", {"id": "9003", "quote_of": "9001"}))
        lines = oc.load(lambda rel: oc.read_local(str(self.diary.root), rel),
                        dt.date(2026, 11, 1), dt.date(2026, 12, 6))
        parsed = oc.parse_receipts(2, lines)
        self.assertEqual(oc.newest_original(parsed), at)
        counted = oc.count(2, lines, at.date(), at.date())
        self.assertEqual(counted["days"][0]["ids"], ["9001"])
        self.assertEqual(max(oc.parse_time(r["at"]) for r in lines if r["kind"] == "x.post"), at)

    def test_count_mode_without_silence_hours_is_unchanged(self):
        diary = Diary(Path(self.tmp.name) / "diary2")
        diary.write("2026-11-25", [receipt(1, "2026-11-25T10:00:00Z", "x.post", id="100")])
        diary.write("2026-12-04", [
            receipt(10, "2026-12-03T08:00:00Z", "x.post", id="201"),
            receipt(11, "2026-12-03T10:00:00Z", "x.reply", id="202", in_reply_to="900"),
            receipt(12, "2026-12-03T11:00:00Z", "x.quote", id="205", quote_of="777"),
            receipt(13, "2026-12-03T12:00:00Z", "x.quote", id="206", quote_of="201"),
            receipt(14, "2026-12-03T13:00:00Z", "x.quote", id="207", quote_of="100"),
            receipt(15, "2026-12-04T22:00:00Z", "github.comment", id=6, number=1, repo="r"),
        ], head=15)
        code, out, _ = self.run_tool("--days", "1", "--until", "2026-12-03", "--json", "--source", str(diary.root))
        self.assertEqual(code, 0)
        self.assertEqual(out["days"], [{"date": "2026-12-03", "complete": True,
                                        "originals": 2, "quotes": 1, "ids": ["201", "205"]}])
        self.assertEqual(set(out), {"at", "days", "total", "zero_days", "incomplete_days",
                                    "skipped", "receipts_through", "source_ok"})

    def test_read_failure_exits_3_and_leaves_flag_files_untouched(self):
        self.original(30)
        os.environ["TEENY_QUIET_HOURS"] = "off"
        code, _, _ = self.run_silence("--silence-hours", "26")
        self.assertEqual(code, 10)
        flag, state = (self.work / "x-silence.json").read_text(), self.state.read_text()
        code, out, err = self.run_silence(
            "--silence-hours", "26",
            read=lambda rel: (_ for _ in ()).throw(oc.SourceError("boom")),
        )
        self.assertEqual(code, 3)
        self.assertIsNone(out)
        self.assertEqual(len(err.strip().splitlines()), 1)
        self.assertEqual((self.work / "x-silence.json").read_text(), flag)
        self.assertEqual(self.state.read_text(), state)

    def test_receipts_with_no_original_at_all(self):
        self.diary.write("2026-12-04", [receipt(1, "2026-12-04T08:00:00Z", "github.comment", id=1)], head=1)
        code, out, _ = self.run_silence("--silence-hours", "26")
        self.assertEqual(code, 10)
        self.assertIsNone(out["last_original_at"])
        self.assertIsNone(out["hours_since"])
        self.assertTrue(out["silent"])
        self.assertEqual(out["since"], NOW.strftime("%Y-%m-%dT%H:%M:%SZ"))

    def test_corrupt_silence_state_is_rebuilt(self):
        self.original(30)
        os.environ["TEENY_QUIET_HOURS"] = "off"
        self.state.write_text('{"since": "not-a-date"}', encoding="utf-8")
        code, out, err = self.run_silence("--silence-hours", "26")
        self.assertEqual(code, 10, err)
        self.assertIn("corrupt", err)
        self.assertEqual(out["since"], NOW.strftime("%Y-%m-%dT%H:%M:%SZ"))

    def test_work_dir_unwritable_exits_3_with_write_error(self):
        self.original(30)
        os.environ["TEENY_QUIET_HOURS"] = "off"
        (self.home / "work").write_text("not a directory", encoding="utf-8")
        code, out, err = self.run_silence("--silence-hours", "26")
        self.assertEqual(code, 3)
        self.assertIsNone(out)
        self.assertEqual(err.strip(), '{"error": "write"}')
        self.assertEqual(json.loads(self.state.read_text())["since"],
                         NOW.strftime("%Y-%m-%dT%H:%M:%SZ"))

    def test_overlapping_runs_leave_no_partial_files(self):
        self.original(30)
        os.environ["TEENY_QUIET_HOURS"] = "off"
        original_write = oc.atomic_write_json
        writes = []

        def tracked(path, obj):
            original_write(path, obj)
            writes.append(path)

        oc.atomic_write_json = tracked
        self.addCleanup(setattr, oc, "atomic_write_json", original_write)
        first = NOW + dt.timedelta(hours=1)
        second = NOW + dt.timedelta(hours=2)
        self.assertEqual(self.run_silence("--silence-hours", "26", now=first)[0], 10)
        self.assertEqual(self.run_silence("--silence-hours", "26", now=second)[0], 10)
        self.assertEqual([Path(p).name for p in writes],
                         ["silence.json", "x-silence.json", "silence.json", "x-silence.json"])
        self.assertEqual(sorted(p.name for p in self.work.iterdir()), ["x-silence.json"])
        self.assertEqual(json.loads((self.work / "x-silence.json").read_text())["checked_at"],
                         second.strftime("%Y-%m-%dT%H:%M:%SZ"))

    def test_since_restarts_when_newer_original_arrives_during_silence(self):
        self.original(30)
        os.environ["TEENY_QUIET_HOURS"] = "off"
        code, first, err = self.run_silence("--silence-hours", "26")
        self.assertEqual(code, 10, err)
        later = NOW + dt.timedelta(hours=3)
        at = self.original(30, now=later, post_id="9002")
        code, second, err = self.run_silence("--silence-hours", "26", now=later)
        self.assertEqual(code, 10, err)
        self.assertTrue(second["silent"])
        self.assertEqual(second["last_original_at"], at.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertEqual(second["since"], later.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertNotEqual(second["since"], first["since"])
        stored = json.loads(self.state.read_text())
        self.assertEqual(stored["since"], second["since"])
        self.assertEqual(stored["last_original_at"], second["last_original_at"])

    def test_state_is_written_before_flag(self):
        self.original(30)
        os.environ["TEENY_QUIET_HOURS"] = "off"
        original_write = oc.atomic_write_json

        def failing_flag(path, obj):
            if Path(path).name == "x-silence.json":
                raise OSError("flag write denied")
            original_write(path, obj)

        oc.atomic_write_json = failing_flag
        self.addCleanup(setattr, oc, "atomic_write_json", original_write)
        code, out, err = self.run_silence("--silence-hours", "26")
        self.assertEqual(code, 3)
        self.assertIsNone(out)
        self.assertEqual(err.strip(), '{"error": "write"}')
        self.assertEqual(json.loads(self.state.read_text())["since"],
                         NOW.strftime("%Y-%m-%dT%H:%M:%SZ"))
        self.assertFalse((self.work / "x-silence.json").exists())

    def test_bad_silence_hours_arguments(self):
        for argv in (("--silence-hours",), ("--silence-hours", "0"), ("silence-hours=-1"),
                     ("silence-hours=abc"), ("silence-hours=nan"), ("silence-hours=inf"),
                     ("--silence-hours", "--json")):
            with self.subTest(argv=argv):
                code, out, err = self.run_silence(*argv)
                self.assertEqual(code, 2)
                self.assertIsNone(out)
                self.assertIn("usage:", err)
                self.assertFalse(self.state.exists())

    def test_quiet_hours_env_is_reported_without_changing_silent(self):
        self.original(30)
        code, out, err = self.run_silence("--silence-hours", "26")
        self.assertEqual(code, 10, err)
        self.assertFalse(out["quiet_now"])
        self.assertIn("unset", err)
        for raw in ("bad", "25-7", "1-24", "8"):
            os.environ["TEENY_QUIET_HOURS"] = raw
            code, out, err = self.run_silence("--silence-hours", "26")
            self.assertEqual(code, 10, err)
            self.assertFalse(out["quiet_now"])
            self.assertIn("malformed", err)
        os.environ["CALENDAR_TZ"] = "UTC"
        for raw, expected in (("off", False), ("none", False), ("0", False),
                              ("8-10", True), ("10-12", False), ("22-2", False)):
            os.environ["TEENY_QUIET_HOURS"] = raw
            code, out, err = self.run_silence("--silence-hours", "26")
            self.assertEqual(code, 10, err)
            self.assertEqual(out["quiet_now"], expected, raw)
            self.assertTrue(out["silent"])


if __name__ == "__main__":
    unittest.main()
