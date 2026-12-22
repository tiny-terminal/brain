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


if __name__ == "__main__":
    unittest.main()
