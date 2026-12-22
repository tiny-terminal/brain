"""Check that every tool in home/tools/ has a bin/box cron job or an ON_DEMAND reason.

Every tool folder directly under home/tools/ (name matching ^[a-z0-9-]+$) must
either be scheduled by a `bin/box <name>` job in brain/cron.toml or declared in
ON_DEMAND below with a valid reason (an open `#<issue>` reference or an
`on demand:` explanation naming who calls it). Stale ON_DEMAND entries (tools
that are now scheduled or whose folder no longer exists) also fail.

This test checks only the tool -> schedule/declaration direction. It does not
duplicate the reverse check that every `bin/box` job names an existing tool:
bin/lib/cron_policy.py:240 already refuses a missing or symlinked tool at load
time, and hands/tests/test_box.py:598 tests that direction.
"""

from __future__ import annotations

import re
import shlex
import tempfile
import tomllib
import unittest
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
TOOL_NAME = re.compile(r"^[a-z0-9-]+$")
ISSUE_REF = re.compile(r"#[0-9]+\b")

#: Tools under home/tools/ with no bin/box job in brain/cron.toml.
#: Each reason must cite an open #<issue> or start with "on demand:" and name
#: who calls the tool. Remove an entry once its tool is scheduled or deleted.
ON_DEMAND: dict[str, str] = {
    "changed-since": "on demand: called by the mind during each wake (brain/agents/mind.md) to skip unchanged routine reads",
    "check-offer": "on demand: run by CI (hands/tests/test_check_offer.py) and when checking docs/offer.md",
    "followers-true": "#1083 (open issue to schedule bin/box followers-true record)",
    "hello": "on demand: template tool exercised by hands/tests/test_box.py and run manually via bin/box hello",
    "post-queue": "#1336 (open issue to schedule a cron drain; called by the mind in brain/agents/mind.md until then)",
    "thread-walk": "on demand: called by the mind or operator to walk Moltbook threads for dispatch landings",
    "voice-data-gate": "on demand: called by the mind before a Tinker voice training run (brain/skills/own-model/SKILL.md)",
}


def tools(root: Path) -> set[str]:
    """Return tool folder names directly under root/home/tools/ matching ^[a-z0-9-]+$."""
    folder = root / "home" / "tools"
    if not folder.is_dir():
        return set()
    return {
        entry.name
        for entry in folder.iterdir()
        if entry.is_dir() and TOOL_NAME.fullmatch(entry.name)
    }


def load_cron(root: Path) -> dict:
    """Parse root/brain/cron.toml with tomllib; raise ValueError on missing or invalid TOML."""
    path = root / "brain" / "cron.toml"
    try:
        return tomllib.loads(path.read_text(encoding="utf-8"))
    except (OSError, tomllib.TOMLDecodeError, UnicodeDecodeError) as exc:
        raise ValueError(f"cannot parse brain/cron.toml: {exc}") from exc


def scheduled(cron: dict) -> dict[str, str]:
    """Map each scheduled tool name to the first job key in cron['jobs'] that runs it."""
    jobs = cron.get("jobs")
    if jobs is None:
        return {}
    if not isinstance(jobs, dict):
        raise ValueError("cannot parse brain/cron.toml: [jobs] must be a table")
    found: dict[str, str] = {}
    for job_key, job in jobs.items():
        if not isinstance(job, dict):
            continue
        for field, value in job.items():
            if not isinstance(value, str):
                continue
            try:
                tokens = shlex.split(value)
            except ValueError as exc:
                if field == "command" or "bin/box" in value:
                    raise ValueError(f"cannot parse command in job {job_key}: {exc}") from exc
                continue
            for index in range(len(tokens) - 1):
                if tokens[index] == "bin/box":
                    name = tokens[index + 1]
                    if TOOL_NAME.fullmatch(name):
                        found.setdefault(name, job_key)
    return found


def _valid_reason(reason: object) -> bool:
    if not isinstance(reason, str):
        return False
    if ISSUE_REF.search(reason):
        return True
    return reason.startswith("on demand:") and bool(reason[len("on demand:"):].strip())


def problems(
    tools: set[str],
    scheduled: dict[str, str],
    on_demand: dict[str, str],
) -> list[str]:
    """Collect all undeclared-tool, bad-reason, and stale-ON_DEMAND problems."""
    out: list[str] = []
    for name in sorted(tools):
        if name not in scheduled and name not in on_demand:
            out.append(f"undeclared tool: {name} (no bin/box job in brain/cron.toml, not in ON_DEMAND)")
    for name in sorted(on_demand):
        reason = on_demand[name]
        if not _valid_reason(reason):
            out.append(f"bad ON_DEMAND reason for {name}: must cite #<issue> or start with 'on demand:'")
        if name in scheduled:
            out.append(f"stale ON_DEMAND entry: {name} (now scheduled in job {scheduled[name]})")
        if name not in tools:
            out.append(f"stale ON_DEMAND entry: {name} (no folder under home/tools/)")
    return out


def check_tree(root: Path, on_demand: dict[str, str] = ON_DEMAND) -> list[str]:
    """Run the cron-tools check over a checkout or fixture tree at root."""
    try:
        cron = load_cron(root)
        sched = scheduled(cron)
    except ValueError as exc:
        return [str(exc)]
    return problems(tools(root), sched, on_demand)


class RepoCronToolsTest(unittest.TestCase):
    def test_every_tool_is_scheduled_or_declared(self):
        found = check_tree(REPO, ON_DEMAND)
        if found:
            self.fail("\n".join(found))

    def test_scheduled_tools_are_detected_and_not_in_on_demand(self):
        sched = scheduled(load_cron(REPO))
        self.assertEqual(sched.get("originals-count"), "originals-count")
        self.assertNotIn("originals-count", ON_DEMAND)
        self.assertEqual(sched.get("promises-due"), "promises-due")
        self.assertNotIn("promises-due", ON_DEMAND)
        # hello appears only in a comment example in brain/cron.toml.
        self.assertNotIn("hello", sched)


class CronToolsHelpersTest(unittest.TestCase):
    def test_tools_discovers_only_matching_direct_folders(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            tools_dir = root / "home" / "tools"
            for name in ("alpha", "beta-2", "0-tool", "__pycache__", ".hidden", "Upper", "has_under", "has.dot"):
                (tools_dir / name).mkdir(parents=True)
            (tools_dir / "alpha" / "nested").mkdir()
            (tools_dir / "plain-file").write_text("not a folder\n", encoding="utf-8")
            self.assertEqual(tools(root), {"alpha", "beta-2", "0-tool"})

    def test_tools_returns_empty_set_when_home_tools_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(tools(Path(tmp)), set())

    def test_scheduled_maps_each_tool_to_first_job_key(self):
        cron = {
            "jobs": {
                "first-alpha": {"schedule": "0 9 * * *", "command": "bin/box alpha"},
                "second-alpha": {"schedule": "0 10 * * *", "command": "bin/box alpha retry"},
                "beta-job": {"schedule": "30 9 * * *", "command": "bin/box beta days=7 log"},
                "other": {"schedule": "0 8 * * *", "command": "bin/act gm"},
                "bare-box": {"schedule": "0 7 * * *", "command": "bin/box"},
                "agent-note": {"schedule": "0 6 * * *", "agent": "mind", "prompt": "Read this week's notes."},
            }
        }
        self.assertEqual(scheduled(cron), {"alpha": "first-alpha", "beta": "beta-job"})

    def test_scheduled_ignores_comments_in_parsed_toml(self):
        cron = tomllib.loads(
            '# [jobs.commented]\n'
            '# command = "bin/box commented"\n'
            '[jobs.heartbeat]\n'
            'schedule = "*/5 * * * *"\n'
            'command = "bin/heartbeat"  # bin/box commented\n'
        )
        self.assertEqual(scheduled(cron), {})

    def test_scheduled_matches_whole_tokens_not_prefixes(self):
        only_drain = {"jobs": {"drain": {"command": "bin/box post-queue-drain"}}}
        self.assertEqual(scheduled(only_drain), {"post-queue-drain": "drain"})
        self.assertNotIn("post-queue", scheduled(only_drain))

        only_queue = {"jobs": {"queue": {"command": "bin/box post-queue post-queue-drain"}}}
        self.assertEqual(scheduled(only_queue), {"post-queue": "queue"})
        self.assertNotIn("post-queue-drain", scheduled(only_queue))

        wrong_bin = {"jobs": {"other": {"command": "bin/box-extra post-queue"}}}
        self.assertEqual(scheduled(wrong_bin), {})

    def test_scheduled_raises_naming_job_key_on_unbalanced_quotes(self):
        cron = {"jobs": {"broken-job": {"schedule": "0 9 * * *", "command": "bin/box 'alpha"}}}
        with self.assertRaises(ValueError) as ctx:
            scheduled(cron)
        self.assertIn("broken-job", str(ctx.exception))

    def test_problems_accepts_scheduled_and_valid_on_demand_tools(self):
        found = problems(
            tools={"alpha", "beta", "gamma"},
            scheduled={"alpha": "run-alpha"},
            on_demand={
                "beta": "#1083",
                "gamma": "on demand: called by the mind during wakes",
            },
        )
        self.assertEqual(found, [])

    def test_problems_reports_undeclared_tool(self):
        found = problems(tools={"orphan"}, scheduled={}, on_demand={})
        self.assertEqual(
            found,
            ["undeclared tool: orphan (no bin/box job in brain/cron.toml, not in ON_DEMAND)"],
        )

    def test_problems_reports_stale_entries(self):
        found = problems(
            tools={"alpha"},
            scheduled={"alpha": "run-alpha"},
            on_demand={
                "alpha": "on demand: called by the mind",
                "ghost": "#999",
            },
        )
        self.assertEqual(
            found,
            [
                "stale ON_DEMAND entry: alpha (now scheduled in job run-alpha)",
                "stale ON_DEMAND entry: ghost (no folder under home/tools/)",
            ],
        )

    def test_problems_reports_bad_on_demand_reasons(self):
        for bad in ("", "   ", "not scheduled", "on demand:", "on demand:   ", "#", "#abc", "#123abc"):
            with self.subTest(reason=bad):
                found = problems(tools={"alpha"}, scheduled={}, on_demand={"alpha": bad})
                self.assertEqual(
                    found,
                    ["bad ON_DEMAND reason for alpha: must cite #<issue> or start with 'on demand:'"],
                )

    def test_problems_collects_all_failures_together(self):
        found = problems(
            tools={"alpha", "beta", "orphan"},
            scheduled={"alpha": "run-alpha"},
            on_demand={
                "alpha": "on demand: mind",
                "beta": "no issue or prefix",
                "ghost": "#42",
            },
        )
        self.assertEqual(
            found,
            [
                "undeclared tool: orphan (no bin/box job in brain/cron.toml, not in ON_DEMAND)",
                "stale ON_DEMAND entry: alpha (now scheduled in job run-alpha)",
                "bad ON_DEMAND reason for beta: must cite #<issue> or start with 'on demand:'",
                "stale ON_DEMAND entry: ghost (no folder under home/tools/)",
            ],
        )

    def test_problems_does_not_duplicate_cron_policy_missing_tool_check(self):
        # Missing tool folders for bin/box jobs are refused by bin/lib/cron_policy.py:240.
        self.assertEqual(problems(tools=set(), scheduled={"missing": "missing-job"}, on_demand={}), [])


class CronToolsFixturesTest(unittest.TestCase):
    def _make_tree(self, tmp: str, tool_names: tuple[str, ...], cron_text: str | None) -> Path:
        root = Path(tmp)
        for name in tool_names:
            (root / "home" / "tools" / name).mkdir(parents=True, exist_ok=True)
        if cron_text is not None:
            cron = root / "brain" / "cron.toml"
            cron.parent.mkdir(parents=True, exist_ok=True)
            cron.write_text(cron_text, encoding="utf-8")
        return root

    def test_fixture_undeclared_tool_yields_undeclared_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_tree(tmp, ("orphan",), "[jobs]\n")
            self.assertEqual(
                check_tree(root, {}),
                ["undeclared tool: orphan (no bin/box job in brain/cron.toml, not in ON_DEMAND)"],
            )

    def test_fixture_on_demand_tool_with_cron_job_yields_stale_line(self):
        with tempfile.TemporaryDirectory() as tmp:
            cron = (
                '[jobs.run-alpha]\n'
                'schedule = "0 9 * * *"\n'
                'command = "bin/box alpha"\n'
            )
            root = self._make_tree(tmp, ("alpha",), cron)
            self.assertEqual(
                check_tree(root, {"alpha": "on demand: called by the mind"}),
                ["stale ON_DEMAND entry: alpha (now scheduled in job run-alpha)"],
            )

    def test_fixture_missing_cron_toml_fails_loudly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_tree(tmp, ("alpha",), None)
            with self.assertRaises(ValueError) as ctx:
                load_cron(root)
            self.assertTrue(str(ctx.exception).startswith("cannot parse brain/cron.toml: "))
            found = check_tree(root, {})
            self.assertEqual(len(found), 1)
            self.assertTrue(found[0].startswith("cannot parse brain/cron.toml: "), found)

    def test_fixture_invalid_cron_toml_fails_loudly(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._make_tree(tmp, ("alpha",), "[jobs.broken\ncommand = ")
            with self.assertRaises(ValueError) as ctx:
                load_cron(root)
            self.assertTrue(str(ctx.exception).startswith("cannot parse brain/cron.toml: "))
            found = check_tree(root, {})
            self.assertEqual(len(found), 1)
            self.assertTrue(found[0].startswith("cannot parse brain/cron.toml: "), found)

    def test_fixture_ignores_folders_not_matching_tool_name_pattern(self):
        with tempfile.TemporaryDirectory() as tmp:
            cron = (
                '[jobs.alpha]\n'
                'schedule = "0 9 * * *"\n'
                'command = "bin/box alpha"\n'
            )
            root = self._make_tree(tmp, ("alpha", "__pycache__", ".cache", "Bad_Name"), cron)
            self.assertEqual(check_tree(root, {}), [])

    def test_fixture_tool_named_only_in_comment_is_not_scheduled(self):
        with tempfile.TemporaryDirectory() as tmp:
            cron = (
                '# [jobs.hello]\n'
                '# schedule = "0 9 * * *"\n'
                '# command = "bin/box hello"\n'
                '[jobs.heartbeat]\n'
                'schedule = "*/5 * * * *"\n'
                'command = "bin/heartbeat"  # bin/box hello\n'
            )
            root = self._make_tree(tmp, ("hello",), cron)
            self.assertEqual(
                check_tree(root, {}),
                ["undeclared tool: hello (no bin/box job in brain/cron.toml, not in ON_DEMAND)"],
            )

    def test_fixture_unbalanced_quotes_fails_naming_job_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            cron = (
                '[jobs.broken-alpha]\n'
                'schedule = "0 9 * * *"\n'
                'command = "bin/box \'alpha"\n'
            )
            root = self._make_tree(tmp, ("alpha",), cron)
            found = check_tree(root, {})
            self.assertEqual(len(found), 1)
            self.assertIn("broken-alpha", found[0])
            self.assertNotIn("undeclared tool", found[0])

    def test_fixture_prefix_tool_names_do_not_cross_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            cron_drain = (
                '[jobs.post-queue-drain]\n'
                'schedule = "0 9 * * *"\n'
                'command = "bin/box post-queue-drain"\n'
            )
            root = self._make_tree(tmp, ("post-queue", "post-queue-drain"), cron_drain)
            self.assertEqual(
                check_tree(root, {}),
                ["undeclared tool: post-queue (no bin/box job in brain/cron.toml, not in ON_DEMAND)"],
            )

        with tempfile.TemporaryDirectory() as tmp:
            cron_queue = (
                '[jobs.post-queue]\n'
                'schedule = "0 9 * * *"\n'
                'command = "bin/box post-queue"\n'
            )
            root = self._make_tree(tmp, ("post-queue", "post-queue-drain"), cron_queue)
            self.assertEqual(
                check_tree(root, {}),
                ["undeclared tool: post-queue-drain (no bin/box job in brain/cron.toml, not in ON_DEMAND)"],
            )

    def test_fixture_missing_tool_in_cron_is_not_rechecked(self):
        with tempfile.TemporaryDirectory() as tmp:
            cron = (
                '[jobs.ghost]\n'
                'schedule = "0 9 * * *"\n'
                'command = "bin/box ghost"\n'
            )
            root = self._make_tree(tmp, (), cron)
            self.assertEqual(check_tree(root, {}), [])


if __name__ == "__main__":
    unittest.main()
