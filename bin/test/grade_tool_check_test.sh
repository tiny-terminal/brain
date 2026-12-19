#!/usr/bin/env bash
# Tests for the `tool` outcome check (bin/lib/cycle_check.py, bin/lib/evolve_outcomes.py;
# docs/evolve.md, "Outcomes"), offline: a scratch root with a fixture tool that
# prints JSON by its first argument, and the real cycle_check graded against it.
# The logic is exercised through the real module, not a copy: grade_tool runs
# the fixture jailed through bin/box (BOX=1 in the scratch secrets), tool_verdict
# scores one reading with its noise margin, grade_one grades a merged change on
# it, grades_lock keeps two daily grades from running at once, and a lock-held
# grade out of dry-run returns the caller's shape. A tool that logs to stderr
# still grades (its JSON is the last object in the output, even nested, and a
# log line holding `[3]` after it is not the reading); a read that fails
# on something temporary stays non-final until the grace limit, then no-data,
# while a badly-formed check grades unmeasured, final; a dry run never runs
# the tool; and the hourly watch reads a failing tool at most once a day per
# entry. A tool check is powered by one successful current reading, and
# `validate`'s tool branch is covered too. A tool whose output the box
# truncates (past 16 KiB) is rejected, final — its tail can hold a nested
# object of a JSON value the tool never finished printing. The box runs the
# candidate tree's copy of a tool (TEENY_CODE_ROOT), not the live
# checkout's, so a tool a change adds runs — but at proposal time only after
# the gate passes, in the lab (the candidate's own state and secrets,
# DRY_RUN on): before the gate the tool does not run at all. In the lab the
# live root's secrets stay protected (`TEENY_LIVE_ROOT`, box.protected),
# and a tool with no broker client falls back to its own reader
# (`TEENY_CLI` unset). A reading that overflows a float is unmeasured,
# final, like a field the tool's JSON never carries — and so is a JSON
# nested too deep to parse: it must not stop the daily grading pass. An
# old-kind check in an empty state still grades no-data.
#
#   bin/test/grade_tool_check_test.sh
set -euo pipefail

here="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
repo="$(cd "$here/../.." && pwd)"
scratch="$(mktemp -d "${TMPDIR:-/tmp}/teeny-grade-tool.XXXXXX")"
cleanup() { rm -rf "$scratch"; }
trap cleanup EXIT

failures=0
pass() { printf 'ok   %s\n' "$1"; }
fail() { printf 'FAIL %s\n' "$1" >&2; failures=$((failures + 1)); }
check() { local name="$1"; shift; if "$@" >/dev/null 2>&1; then pass "$name"; else fail "$name"; fi; }

root="$scratch/root"
mkdir -p "$root/home/tools/fixture" "$root/home/tools/evil" "$root/state" "$root/secrets"
: >"$root/secrets/evolve.env"
printf 'BOX=1\nDRY_RUN=0\n' >"$root/secrets/teeny.env"
# A committed symlink at home/tools/<name>/run that points at /bin/sh.
ln -s /bin/sh "$root/home/tools/evil/run"
# A linked tool folder: the box refuses it, so validation must too.
ln -s fixture "$root/home/tools/linked"
# A folder with two entries: the box runs `run`, never `run.py`.
mkdir -p "$root/home/tools/duo"
cat >"$root/home/tools/duo/run" <<'DUO'
#!/usr/bin/env python3
import json
print(json.dumps({"max_step": 12}))
DUO
cat >"$root/home/tools/duo/run.py" <<'DUO'
#!/usr/bin/env python3
import json
print(json.dumps({"max_step": 99}))
DUO
chmod +x "$root/home/tools/duo/run.py"
# `run` stays non-executable on purpose: the box then runs it through the
# python shebang (bin/lib/box.py _argv), never /usr/bin/env under the jail.

cat >"$root/home/tools/fixture/run.py" <<'TOOL'
#!/usr/bin/env python3
"""A tool the grade reads: its JSON by its first argument (the box passes
only plain words, so the mode rides on the command, never the environment)."""
import json, os, subprocess, sys, time
mode = sys.argv[1] if len(sys.argv) > 1 else "ok"
if mode == "sleep":
    time.sleep(10)
elif mode == "exit3":
    sys.exit(3)
elif mode == "badjson":
    print("not json")
elif mode == "missing":
    print(json.dumps({"other": 1}))
elif mode == "nonnumber":
    print(json.dumps({"max_step": "twelve"}))
elif mode == "nested":
    print(json.dumps({"summary": {"max_step": 9}}))
elif mode == "warn":
    # A log line on stderr before the JSON: the box mixes stderr into the
    # output, so the JSON is the last value in it, not the only thing.
    print("DeprecationWarning: this tool is old", file=sys.stderr)
    print(json.dumps({"max_step": 12}))
elif mode == "warn-after":
    # The JSON first, a log line after it: still the last JSON value.
    # flush: stdout is buffered, so without it the stderr log reaches the
    # pipe first and the case stops testing a trailing log line.
    print(json.dumps({"max_step": 12}), flush=True)
    print("done, logged after the JSON", file=sys.stderr)
elif mode == "multiline":
    # Pretty-printed JSON over several lines: the last JSON value, not the
    # last non-empty line (which is just "}").
    print(json.dumps({"max_step": 12}, indent=2))
elif mode == "warn-nested":
    # A log line on stderr, then nested JSON: the whole object, not the
    # innermost value — the old backward scan gave back {"max_step": 99}.
    print("DeprecationWarning: this tool is old", file=sys.stderr)
    print(json.dumps({"max_step": 12, "detail": {"max_step": 99}}))
elif mode == "warn-nested-summary":
    # The same, with the field one level down: the whole object, so
    # summary.max_step reads 9 — the old scan gave back {"max_step": 9}
    # and the field lookup failed.
    print("starting the tool", file=sys.stderr)
    print(json.dumps({"summary": {"max_step": 9}}))
elif mode == "warn-brackets":
    # The JSON first, a log line holding [3] after it: the object, not
    # the brackets.
    # flush: stdout is buffered, so without it the stderr log reaches the
    # pipe first and the case stops testing a trailing [3].
    print(json.dumps({"max_step": 12}), flush=True)
    print("counts: [3] seen", file=sys.stderr)
elif mode == "padded":
    # The CodeRabbit example: a 20 000-character string inside the JSON
    # pushes the output past the box's 16 KiB tail, so the tail holds only
    # the nested {"max_step": 99} — the grade rejects the read instead of
    # recording 99 and undoing the merge.
    print(json.dumps({"max_step": 12, "padding": "x" * 20000, "detail": {"max_step": 99}}))
elif mode == "chatty":
    # Twenty KiB of log lines before a small JSON: the JSON itself is whole
    # in the tail, but the grade cannot know that from the tail alone — the
    # box only kept the tail — so it is rejected all the same. Keep a
    # tool's output short and its JSON last.
    for i in range(400):
        print(f"log line {i}: " + "y" * 48, file=sys.stderr)
    print(json.dumps({"max_step": 12}))
elif mode == "deep":
    # The CodeRabbit probe: a JSON nested 1100 deep (2 226 bytes, under the
    # box's 16 KiB limit, so it is read, not truncated) — json.loads raises
    # RecursionError on it, not ValueError, and the grade must read it as
    # an invalid reading, not let the exception stop the grading pass.
    print('{"max_step":12,"detail":' + '[' * 1100 + '0' + ']' * 1100 + '}')
elif mode == "huge":
    # A huge integer at the graded field: it overflows float(), so the
    # grade must read it as unmeasured — not crash the grading pass.
    print(json.dumps({"max_step": 10**309}))
elif mode == "cli-fallback":
    # Like originals-count's reader: with a broker client, read through
    # it; without one, fall back to the tool's own reader. The lab
    # installs no client, so the box must leave TEENY_CLI unset there —
    # on the old code it named a path that does not exist and the tool
    # exited 3.
    cli = os.environ.get("TEENY_CLI")
    if cli:
        try:
            subprocess.run([cli, "fetch", "{}"], capture_output=True, timeout=5)
        except OSError:
            sys.exit(3)
        print(json.dumps({"max_step": 12}))
    else:
        print(json.dumps({"max_step": 7}))
elif mode == "touch":
    # The box runs the tool with its own folder as the working folder.
    open("sentinel", "w").write("ran")
    print(json.dumps({"max_step": 1}))
elif mode == "orphan":
    # Fork a child that writes after the grade's timeout, then sleep on:
    # with the old SIGKILL timeout the child outlived the box and wrote;
    # with SIGTERM the box reaps it first, so nothing is written.
    if os.fork() == 0:
        time.sleep(4)
        open("orphan", "w").write("ran")
        os._exit(0)
    time.sleep(10)
    print(json.dumps({"max_step": 12}))
else:
    print(json.dumps({"max_step": 12}))
TOOL
chmod +x "$root/home/tools/fixture/run.py"

# The tests' clock: 2026-12-06 12:00 UTC, so a merge 8 days ago is due and
# one 3 days ago is too-early on a 7 day goal.
export TEENY_ROOT="$root" TEENY_STATE="$root/state" TEENY_SECRETS="$root/secrets" \
  EVOLVE_NOW=1796558400 DRY_RUN=1 FIXTURE_SENTINEL="$root/state/box/tools/fixture/sentinel" \
  ORPHAN_SENTINEL="$root/state/box/tools/fixture/orphan"

driver="$scratch/driver.py"
cat >"$driver" <<'PY'
import json, os, re, subprocess, sys, time
from pathlib import Path
sys.path.insert(0, sys.argv[1])
import cycle_check as cc
import evolve
import evolve_outcomes as eo

ecfg = evolve.load_config()
now = evolve.now()
DAY = 86400.0

def check(**over):
    got = {"kind": "tool", "cmd": "home/tools/fixture/run.py",
           "field": "max_step", "direction": "fall", "target": 30}
    got.update(over)
    return got

def goal(**over):
    got = {"issue": 921, "metric": "max_step", "baseline": "47", "target": "30", "days": 7,
           "check": check()}
    got.update(over)
    return got

def cand(days_ago):
    return {"pr_number": 1, "merged_at": evolve.iso(now - days_ago * DAY)}

def eq(got, want, name):
    if got != want:
        print(f"{name}: got {got!r}, want {want!r}", file=sys.stderr)
        sys.exit(1)

case = sys.argv[2]
if case == "tool-ok":
    eq(cc.grade_tool(check()), (12.0, None), case)
elif case == "tool-nested":
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py nested", field="summary.max_step")), (9.0, None), case)
elif case == "tool-exit3":
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py exit3")), (None, "tool exit 3"), case)
elif case == "tool-badjson":
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py badjson")), (None, "field max_step missing"), case)
elif case == "tool-missing":
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py missing")), (None, "field max_step missing"), case)
elif case == "tool-nonnumber":
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py nonnumber")), (None, "field max_step missing"), case)
elif case == "tool-huge":
    # A huge integer reading overflows float(): unmeasured, final — the
    # grade does not crash, and the daily pass still writes grades.json.
    # The same guard covers targets and baselines: a huge target in the
    # check falls back to the goal's target, a huge baseline reads as no
    # baseline, and with no finite target anywhere the grade is
    # unmeasured instead of raising.
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py huge")), (None, "field max_step missing"), case)
    eq(eo._tool_number(10**309), None, case)
    eq(eo._tool_number(10**308), 1e308, case)
    eq(eo._tool_number("47"), 47.0, case)
    r = cc.grade_one(ecfg, cand(8), goal(check=check(target=10**309)), now)
    eq(r["grade"], "worked", case)
    eq(r["target"], 30.0, case)
    r = cc.grade_one(ecfg, cand(8), goal(baseline=10**309), now)
    eq(r["grade"], "worked", case)
    eq(r["baseline"], None, case)
    r = cc.grade_one(ecfg, cand(8), goal(check=check(target=10**309), target=10**309), now)
    eq(r["grade"], "unmeasured", case)
    assert "numeric target" in r["why"], r["why"]
elif case == "tool-deep":
    # A deeply nested JSON raises RecursionError in json.loads, not
    # ValueError — and grade_tool caught only ValueError, so the exception
    # escaped grade_one and stopped _grade before grades.json was written.
    # The reading is invalid, final ("field ..." is in BAD_TOOL_READ): the
    # grade is unmeasured and the daily pass goes on to the next grade.
    # Do not resume scanning inside the rejected nested value.
    # The review's probe nests 1100 deep: that raises on Python 3.11,
    # which CI runs, so the fixture carries a raising payload through the
    # box, end to end. This VM's 3.12 parses that far (its C scanner
    # raises only around depth 10000 — past the box's 16 KiB tail, so no
    # fixture can carry a raising payload through the box here): the
    # mechanism is proven on the real helper at a depth that raises here,
    # and the boundary is proven with that same raise, stubbed in.
    probe1100 = '{"max_step":12,"detail":' + '[' * 1100 + '0' + ']' * 1100 + '}'
    try:
        cc._last_json(probe1100)
        raises_here = False
    except RecursionError:
        raises_here = True
    if raises_here:
        eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py deep")), (None, "field max_step missing"), case)
        r = cc.grade_one(ecfg, cand(8), goal(check=check(cmd="home/tools/fixture/run.py deep")), now)
    else:
        depth = 1100
        while True:
            depth *= 2
            assert depth <= 40000, "deeply nested JSON never raised"
            try:
                cc._last_json('{"max_step":12,"detail":' + '[' * depth + '0' + ']' * depth + '}')
            except RecursionError:
                break
        real_last_json = cc._last_json
        def raising(text):
            raise RecursionError("deeply nested JSON")
        cc._last_json = raising
        try:
            eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py deep")), (None, "field max_step missing"), case)
            r = cc.grade_one(ecfg, cand(8), goal(check=check(cmd="home/tools/fixture/run.py deep")), now)
        finally:
            cc._last_json = real_last_json
    eq(r["grade"], "unmeasured", case)
    assert "field max_step missing" in r["why"], r["why"]
    assert not cc._tool_read_transient(r["why"]), r["why"]
elif case == "tool-stderr":
    # The tool's JSON is the last value in the mixed output, not the whole
    # of it: a warning before it, a log line after it, or pretty-printing
    # over several lines all still grade.
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py warn")), (12.0, None), case)
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py warn-after")), (12.0, None), case)
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py multiline")), (12.0, None), case)
elif case == "tool-stderr-nested":
    # Nested JSON beside a log line: the last top-level *object*, not the
    # innermost nested value — the old backward scan read {"max_step": 99}
    # out of the first (and graded `hurt` against baseline 47, target 30),
    # {"max_step": 9} out of the second (so the field lookup failed), and
    # [3] out of the third.
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py warn-nested")), (12.0, None), case)
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py warn-nested-summary",
                           field="summary.max_step")), (9.0, None), case)
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py warn-brackets")), (12.0, None), case)
elif case == "tool-truncated":
    # The box keeps only the last 16 KiB of what a tool prints: the
    # review's example — a JSON holding a 20 000-character string — comes
    # back from the truncated tail as its nested {"max_step": 99}, and with
    # direction fall, baseline 47, target 30 the daily grade would record
    # `hurt` and undo the merge. The reading is rejected instead, final:
    # a tool that prints past the tail must print less, not be re-read.
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py padded")), (None, "box output truncated"), case)
    # Twenty KiB of log lines before a small JSON: the JSON itself is whole
    # in the tail, but the grade cannot know the reading is complete — the
    # box only kept the tail — so it is rejected all the same.
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py chatty")), (None, "box output truncated"), case)
elif case == "grade-truncated":
    # A truncated read is unmeasured, final — the tool's output does not
    # shrink on retry, so tomorrow would read the same tail.
    r = cc.grade_one(ecfg, cand(8), goal(check=check(cmd="home/tools/fixture/run.py padded")), now)
    eq(r["grade"], "unmeasured", case)
    assert "box output truncated" in r["why"], r["why"]
elif case == "tool-candidate-root":
    # The box must run the candidate tree's copy of the tool, not the live
    # checkout's: the live root's fixture prints 12, the candidate's prints
    # 7 — and a tool only the candidate has runs at all. Before this fix
    # grade_tool set only the working directory, and the box resolved the
    # tool through the live TEENY_ROOT, so a tool the change adds came back
    # "no tool" (or the live version's number, when the name matched).
    from pathlib import Path as _Path
    cand = _Path(os.environ["TEENY_ROOT"]).parent / "cand"
    (cand / "home" / "tools" / "fixture").mkdir(parents=True, exist_ok=True)
    (cand / "home" / "tools" / "candonly").mkdir(parents=True, exist_ok=True)
    (cand / "home" / "tools" / "fixture" / "run.py").write_text(
        "#!/usr/bin/env python3\nimport json\nprint(json.dumps({\"max_step\": 7}))\n")
    (cand / "home" / "tools" / "candonly" / "run.py").write_text(
        "#!/usr/bin/env python3\nimport json\nprint(json.dumps({\"max_step\": 5}))\n")
    eq(cc.grade_tool(check(), root=cand), (7.0, None), case)
    eq(cc.grade_tool(check(cmd="home/tools/candonly/run.py"), root=cand), (5.0, None), case)
    # Before the gate the power read is deferred, not a verdict — and the
    # tool does not run at all (power-lab, below, proves it with a
    # sentinel). After the gate, in the lab, the candidate's reading powers
    # the check.
    got = evolve.check_power(ecfg, check(), cand, "main")
    eq(got["powered"], False, case)
    assert got.get("deferred") is True, got
    got = evolve.check_power(ecfg, check(), cand, "main", lab=True)
    eq(got["powered"], True, case)
    assert "reads 7.0 now" in got["why"], got["why"]
elif case == "power-lab":
    # A tool check is powered only after the gate passes, in the lab: the
    # pre-gate read runs nothing at all, and the lab read runs the
    # candidate's tool in the candidate's own state — never the live box.
    # On the old code the pre-gate read ran the tool, so the sentinel
    # assertion fails there; the lab=True call fails there too.
    from pathlib import Path as _Path
    import evolve_selection as _sel
    cand = _Path(os.environ["TEENY_ROOT"]).parent / "candlab"
    (cand / "home" / "tools" / "fixture").mkdir(parents=True, exist_ok=True)
    (cand / "home" / "tools" / "fixture" / "run.py").write_text(
        "#!/usr/bin/env python3\nimport json\nopen(\"sentinel\", \"w\").write(\"ran\")\n"
        "print(json.dumps({\"max_step\": 7}))\n")
    sentinel = cand / "state" / "box" / "tools" / "fixture" / "sentinel"
    live_ledger = _Path(os.environ["TEENY_ROOT"]) / "state" / "box" / "ledger.jsonl"
    live_before = live_ledger.read_text() if live_ledger.exists() else ""
    # Pre-gate: deferred, not powered — and the tool never runs.
    got = evolve.check_power(ecfg, check(), cand, "main")
    eq(got["powered"], False, case)
    assert got.get("deferred") is True, got
    assert "gate" in got["why"] and "lab" in got["why"], got
    assert not sentinel.exists(), "pre-gate check_power ran the tool"
    # The lab's own environment: its root, state and secrets, DRY_RUN on,
    # and BOX on from a secrets file of its own — nothing of the operator's.
    env = evolve.lab_box_env(cand)
    eq(env["DRY_RUN"], "1", case)
    eq(env["TEENY_ROOT"], str(cand), case)
    eq(env["TEENY_SECRETS"], str(cand / "secrets"), case)
    eq((cand / "secrets" / "teeny.env").read_text(), "BOX=1\n", case)
    # Post-gate, in the lab: powered by the candidate's reading — a tool
    # only the candidate has counts, so a change that adds a tool (#920)
    # can still be powered.
    got = evolve.check_power(ecfg, check(), cand, "main", lab=True)
    eq(got["powered"], True, case)
    assert "reads 7.0 now" in got["why"], got["why"]
    eq(_sel.unproven({"verdict": "pass", "signal": "same"}, got), None, case)
    # The run happened in the lab's own state: its sentinel and its ledger
    # row are in the candidate tree, and the live ledger is untouched.
    assert sentinel.exists(), "lab read did not run the tool"
    ledger = cand / "state" / "box" / "ledger.jsonl"
    assert ledger.exists() and '"fixture"' in ledger.read_text(), "no ledger row in the lab state"
    live_after = live_ledger.read_text() if live_ledger.exists() else ""
    eq(live_after, live_before, case)
elif case == "lab-live-protected":
    # The lab box keeps the LIVE root's secrets protected: lab_box_env
    # carries the live root, and box.protected() lists it — so a grant
    # holding the live secrets (the /opt grant, when the live root sits
    # under /opt) is refused, as it is for the live box. On the old code
    # the lab's protected list held only the candidate tree's paths, and
    # the same grant passed — the tool could read the live secrets.
    import box as _box
    import jail as _jail
    live = Path(os.environ["TEENY_ROOT"])
    cand = live.parent / "candprot"
    (cand / "home" / "tools" / "fixture").mkdir(parents=True, exist_ok=True)
    (cand / "home" / "tools" / "fixture" / "run.py").write_text(
        "#!/usr/bin/env python3\nimport json\nprint(json.dumps({\"max_step\": 12}))\n")
    env = evolve.lab_box_env(cand)
    eq(env.get("TEENY_LIVE_ROOT"), str(live), case)
    # The box process in the lab: TEENY_ROOT is the candidate tree, and
    # TEENY_LIVE_ROOT is the live root.
    old_root = os.environ.get("TEENY_ROOT")
    os.environ["TEENY_ROOT"] = str(cand)
    os.environ["TEENY_LIVE_ROOT"] = str(live)
    try:
        closed = [str(p) for p in _box.protected()]
    finally:
        os.environ["TEENY_ROOT"] = old_root
        os.environ.pop("TEENY_LIVE_ROOT", None)
    assert str(live / "secrets") in closed, closed
    assert str(live / ".git") in closed, closed
    assert str(live / "state") in closed, closed
    # The grant check, with the live root under /opt: the /opt grant is
    # refused with the live paths protected, and passes without them —
    # the old lab's list, which is what the bug was.
    try:
        _jail.check_grants(["/opt"], [Path("/opt/brain/secrets")])
        sys.exit(1)
    except _jail.Unavailable:
        pass
    _jail.check_grants(["/opt"], [cand / "secrets"])
    # The lab read itself still works: the live root here is not under a
    # granted path, so the fix changes nothing for the normal read.
    eq(cc.grade_tool(check(), root=cand, lab=True), (12.0, None), case)
elif case == "lab-cli-fallback":
    # The lab installs no broker client, so the box leaves TEENY_CLI
    # unset and a tool falls back to its own reader — on the old code the
    # box named a client that does not exist and the tool exited 3. The
    # same holds outside the lab when no client is installed (the tests'
    # live root has none either).
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py cli-fallback"), lab=True), (7.0, None), case)
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py cli-fallback")), (7.0, None), case)
elif case == "tool-disallowed":
    eq(cc.grade_tool(check(cmd="/bin/sh -c 'id'")), (None, "cmd not allowed"), case)
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py a; id")), (None, "cmd not allowed"), case)
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py ../../x")), (None, "cmd not allowed"), case)
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py --days 7")), (None, "cmd not allowed"), case)
    eq(cc.grade_tool(check(cmd="home/tools/evil/run")), (None, "cmd not allowed"), case)
    eq(cc.grade_tool(check(cmd="home/tools/linked/run.py")), (None, "cmd not allowed"), case)
    eq(cc.grade_tool(check(cmd="home/tools/1metric/run.py")), (None, "cmd not allowed"), case)
    eq(cc.grade_tool(check(cmd="home/tools/abcdefghijklmnopqrstuvwxyz123456/run.py")),
       (None, "cmd not allowed"), case)
    eq(cc.grade_tool(check(field="")), (None, "field missing"), case)
elif case == "tool-entry-mismatch":
    # The box runs the folder's `run`, never the `run.py` the check names.
    eq(cc.grade_tool(check(cmd="home/tools/duo/run.py")), (None, "cmd not allowed"), case)
    eq(cc.grade_tool(check(cmd="home/tools/duo/run")), (12.0, None), case)
elif case == "tool-timeout-orphan":
    os.environ["CYCLE_TOOL_TIMEOUT"] = "2"
    t0 = time.time()
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py orphan")), (None, "timeout"), case)
    assert time.time() - t0 < 10, "timeout took too long"
    time.sleep(5)
    assert not os.path.exists(os.environ["ORPHAN_SENTINEL"]), "orphaned tool child wrote after the timeout"
elif case == "tool-timeout":
    os.environ["CYCLE_TOOL_TIMEOUT"] = "2"
    t0 = time.time()
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py sleep")), (None, "timeout"), case)
    assert time.time() - t0 < 10, "timeout took too long"
elif case == "verdicts":
    eq(cc.tool_verdict("fall", 12, 47, 30), "worked", case)
    eq(cc.tool_verdict("fall", 40, 47, 30), "no-effect", case)
    eq(cc.tool_verdict("fall", 48, 47, 30), "no-effect", case)
    eq(cc.tool_verdict("fall", 49, 47, 30), "hurt", case)
    eq(cc.tool_verdict("fall", 50, 47, 30), "hurt", case)
    eq(cc.tool_verdict("rise", 40, 10, 30), "worked", case)
    eq(cc.tool_verdict("rise", 20, 10, 30), "no-effect", case)
    eq(cc.tool_verdict("rise", 5, 10, 30), "hurt", case)
    eq(cc.tool_verdict("fall", 12, None, 30), "worked", case)
    eq(cc.tool_verdict("fall", 40, None, 30), "no-effect", case)
    eq(cc.tool_verdict("rise", 5, None, 30), "no-effect", case)
    # The baseline already meets the target: the reading is graded against
    # the baseline, not the target — a worse reading is not `worked` just
    # because it still meets the target, and at or better is `worked`.
    eq(cc.tool_verdict("fall", 29, 20, 30), "hurt", case)
    eq(cc.tool_verdict("fall", 20, 20, 30), "worked", case)
    eq(cc.tool_verdict("fall", 20.5, 20, 30), "no-effect", case)
    eq(cc.tool_verdict("rise", 31, 40, 30), "hurt", case)
    eq(cc.tool_verdict("rise", 40, 40, 30), "worked", case)
    eq(cc.tool_verdict("rise", 39.5, 40, 30), "no-effect", case)
    # No promised improvement (baseline == target): the margin has a
    # floor, so jitter grades `no-effect`, not `hurt` — but a real move
    # past it still does.
    eq(cc.tool_verdict("fall", 30.01, 30, 30), "no-effect", case)
    eq(cc.tool_verdict("fall", 30.5, 30, 30), "hurt", case)
    eq(cc.tool_verdict("rise", 29.99, 30, 30), "no-effect", case)
    eq(cc.tool_verdict("rise", 29.5, 30, 30), "hurt", case)
elif case == "validate-tool":
    # evolve_outcomes.validate's tool branch: a missing or non-numeric
    # target, a `zero` direction, and the field's shape are all sent back
    # at proposal time, and a well-formed tool check passes.
    from pathlib import Path as _Path
    tree = _Path(os.environ["TEENY_ROOT"])
    base = check()
    for bad, why in (
            ({**base, "target": None}, "target"),
            ({"kind": "tool", "cmd": base["cmd"], "field": "max_step", "target": "thirty",
              "direction": "fall"}, "target"),
            ({**base, "target": True}, "target"),
            ({**base, "direction": "zero"}, "direction"),
            ({**base, "field": "max-step"}, "field"),
            ({**base, "field": "a..b"}, "field")):
        try:
            eo.validate(bad, tree)
        except eo.BadCheck as exc:
            assert why in str(exc), (bad, str(exc))
        else:
            print(f"{case}: validate accepted {bad!r}", file=sys.stderr)
            sys.exit(1)
    got = eo.validate(base, tree)
    eq(got["kind"], "tool", case)
    eq(got["target"], 30, case)
    eq(got["direction"], "fall", case)
elif case == "check-power-tool":
    # A tool check is powered by one successful current reading, in the lab
    # after the gate passes: before the gate the read is deferred and the
    # tool does not run at all — and a tool that cannot be read now is
    # unpowered with the read's own reason, never the ledger's. With a
    # powered check the candidate is no longer unproven.
    from pathlib import Path as _Path
    import evolve_selection as _sel
    tree = _Path(os.environ["TEENY_ROOT"])
    got = evolve.check_power(ecfg, check(), tree, "main")
    eq(got["powered"], False, case)
    assert got.get("deferred") is True, got
    got = evolve.check_power(ecfg, check(), tree, "main", lab=True)
    eq(got["powered"], True, case)
    assert "reads 12.0 now" in got["why"], got["why"]
    got = evolve.check_power(ecfg, check(cmd="/bin/sh -c id"), tree, "main", lab=True)
    eq(got["powered"], False, case)
    assert "cmd not allowed" in got["why"], got["why"]
    assert "ledger" not in got["why"], got["why"]
    # The lab read must not clobber the live root's own switches: its
    # secrets file still says DRY_RUN=0 (a lab_box_env that overwrote the
    # file broke grade-lock-nondry, which needs dry off after the grade).
    assert "DRY_RUN=0" in (_Path(os.environ["TEENY_SECRETS"]) / "teeny.env").read_text(), "lab read clobbered teeny.env"
    got = evolve.check_power(ecfg, check(), tree, "main", lab=True)
    eq(_sel.unproven({"verdict": "pass", "signal": "same"}, got), None, case)
elif case == "grade-worked":
    r = cc.grade_one(ecfg, cand(8), goal(), now)
    eq((r["grade"], r["value"], r["baseline"], r["target"]), ("worked", 12.0, 47.0, 30.0), case)
    assert r["check"].startswith("tool: home/tools/fixture/run.py"), r["check"]
elif case == "grade-hurt":
    r = cc.grade_one(ecfg, cand(8), goal(check=check(direction="rise")), now)
    eq(r["grade"], "hurt", case)
elif case == "grade-noeffect":
    r = cc.grade_one(ecfg, cand(8), goal(check=check(target=5), target="5"), now)
    eq(r["grade"], "no-effect", case)
elif case == "grade-nobaseline":
    r = cc.grade_one(ecfg, cand(8), goal(baseline="unknown"), now)
    eq((r["grade"], r["baseline"]), ("worked", None), case)
    r = cc.grade_one(ecfg, cand(8), goal(baseline="unknown", check=check(direction="rise")), now)
    eq(r["grade"], "no-effect", case)
elif case == "grade-tooearly":
    r = cc.grade_one(ecfg, cand(3), goal(), now)
    eq((r["grade"], r.get("so_far")), ("too-early", "worked"), case)
elif case == "grade-tooearly-norun":
    # Merged half a day ago: too-early with no span yet, so the tool never runs.
    c = {"pr_number": 1, "merged_at": evolve.iso(now - 12 * 3600)}
    r = cc.grade_one(ecfg, c, goal(check=check(cmd="home/tools/fixture/run.py touch")), now)
    eq(r["grade"], "too-early", case)
    assert "so_far" not in r, r
    assert not os.path.exists(os.environ["FIXTURE_SENTINEL"]), "tool ran too early"
elif case == "grade-baddirection":
    r = cc.grade_one(ecfg, cand(8), goal(check=check(direction="sideways")), now)
    eq(r["grade"], "unmeasured", case)
    assert "direction" in r["why"], r["why"]
elif case == "grade-notarget":
    g = goal(target="not-a-number")
    g["check"] = dict(g["check"])
    del g["check"]["target"]
    r = cc.grade_one(ecfg, cand(8), g, now)
    eq(r["grade"], "unmeasured", case)
    assert "target" in r["why"], r["why"]
elif case == "grade-badcmd":
    r = cc.grade_one(ecfg, cand(8), goal(check=check(cmd="/bin/sh -c id")), now)
    eq((r["grade"], r["why"]), ("unmeasured", "cmd not allowed"), case)
elif case == "grade-field-missing":
    # A badly-formed check (the tool's JSON never carries the field) is
    # unmeasured, final — not a transient read.
    r = cc.grade_one(ecfg, cand(8), goal(check=check(cmd="home/tools/fixture/run.py badjson")), now)
    eq(r["grade"], "unmeasured", case)
    assert "field max_step missing" in r["why"], r["why"]
elif case == "grade-transient-retry":
    # A read that fails on something temporary (here: the 60 s timeout)
    # stays non-final while the grace limit has not passed: too-early,
    # retrying tomorrow — never unmeasured for good.
    os.environ["CYCLE_TOOL_TIMEOUT"] = "2"
    r = cc.grade_one(ecfg, cand(8), goal(check=check(cmd="home/tools/fixture/run.py sleep")), now)
    eq(r["grade"], "too-early", case)
    assert "retrying until" in r["why"] and "timeout" in r["why"], r["why"]
    eq(r["ready"], evolve.iso(now + 86400), case)
    assert r.get("value") is None, r
elif case == "grade-transient-grace-over":
    # Past the grace limit (merged 10 days ago on a 7 day goal, GRACE_DAYS
    # 2: the grace ended yesterday) the same failed read is no-data.
    os.environ["CYCLE_TOOL_TIMEOUT"] = "2"
    r = cc.grade_one(ecfg, cand(10), goal(check=check(cmd="home/tools/fixture/run.py sleep")), now)
    eq(r["grade"], "no-data", case)
    assert "timeout" in r["why"], r["why"]
elif case == "grade-dry-norun":
    # A dry run never runs the tool: no sentinel, unmeasured with why.
    r = cc.grade_one(ecfg, cand(8), goal(check=check(cmd="home/tools/fixture/run.py touch")), now, dry=True)
    eq(r["grade"], "unmeasured", case)
    assert "dry run" in r["why"], r["why"]
    assert not os.path.exists(os.environ["FIXTURE_SENTINEL"]), "dry run ran the tool"
elif case == "score-throttle":
    # The hourly watch reads a failing tool at most once a day per entry:
    # the first failed read returns a tool_read_at (no verdict), a second
    # pass within the day does not run the tool at all, and a pass after a
    # day runs it again.
    os.environ["CYCLE_TOOL_TIMEOUT"] = "2"
    src = eo.Sources(hands_db=Path("/nonexistent"), act_dir=Path("/nonexistent"),
                     tick_runs=Path("/nonexistent"),
                     cron_failures=lambda names, s, u: None, infra=re.compile("never"))
    entry = {"id": "g1c1", "merged_at": evolve.iso(now - 8 * DAY),
             "check": check(cmd="home/tools/fixture/run.py sleep")}
    got = eo.score(entry, 7, {}, src, now, min_events=4, p=0.1, ask=None, model=None)
    assert got is not None and "verdict" not in got and "tool_read_at" in got, got
    entry = {**entry, "tool_read_at": got["tool_read_at"],
             "check": check(cmd="home/tools/fixture/run.py touch")}
    got = eo.score(entry, 7, {}, src, now + 3600, min_events=4, p=0.1, ask=None, model=None)
    eq(got, None, case)
    assert not os.path.exists(os.environ["FIXTURE_SENTINEL"]), "throttled read ran the tool"
    entry = {**entry, "tool_read_at": evolve.iso(now - 25 * 3600)}
    got = eo.score(entry, 7, {}, src, now + 3600, min_events=4, p=0.1, ask=None, model=None)
    assert got is not None and got.get("verdict") == "worked", got
    assert os.path.exists(os.environ["FIXTURE_SENTINEL"]), "read after a day did not run the tool"
elif case == "lock-blocked":
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "\n".join([
             "import sys, time",
             "sys.path.insert(0, sys.argv[1])",
             "import cycle_check as cc",
             "with cc.grades_lock():",
             "    time.sleep(10)",
         ]),
         sys.argv[1]])
    try:
        time.sleep(2)
        try:
            with cc.grades_lock():
                print("second acquire should have raised BlockingIOError", file=sys.stderr)
                sys.exit(1)
        except BlockingIOError:
            pass
    finally:
        holder.terminate()
elif case == "grade-lock-nondry":
    # Out of dry-run, a lock-held grade returns the caller's shape
    # (stage_grade reads counts/acted outside its try block), not a dict
    # without them. The shell exports DRY_RUN=1; the scratch secrets say
    # DRY_RUN=0, so dropping it from the environment is enough.
    holder = subprocess.Popen(
        [sys.executable, "-c",
         "\n".join([
             "import sys, time",
             "sys.path.insert(0, sys.argv[1])",
             "import cycle_check as cc",
             "with cc.grades_lock():",
             "    time.sleep(10)",
         ]),
         sys.argv[1]])
    try:
        time.sleep(2)
        os.environ.pop("DRY_RUN", None)
        got = cc.grade(dry=False)
        eq(got.get("skipped"), "grades lock held", case)
        eq(got.get("grades"), [], case)
        eq(got.get("acted"), [], case)
        eq(got.get("counts"), {}, case)
    finally:
        holder.terminate()
elif case == "regression-oldkind":
    # An outbound check in an empty state still grades no-data, not unmeasured.
    old = {"issue": 100, "metric": "x posts", "baseline": "10", "target": "5", "days": 7,
           "check": {"kind": "outbound", "surface": "x", "direction": "fall"}}
    r = cc.grade_one(ecfg, cand(8), old, now)
    eq(r["grade"], "no-data", case)
    assert r["check"].startswith("outbound: x sends"), r["check"]
    r = cc.grade_one(ecfg, cand(3), old, now)
    eq((r["grade"], r.get("so_far")), ("too-early", "no-data"), case)
else:
    print(f"unknown case {case}", file=sys.stderr)
    sys.exit(2)
PY

lib="$repo/bin/lib"
for case in tool-ok tool-nested tool-exit3 tool-badjson tool-missing tool-nonnumber \
    tool-stderr tool-stderr-nested tool-disallowed tool-entry-mismatch tool-timeout tool-timeout-orphan verdicts \
    tool-truncated grade-truncated tool-candidate-root power-lab tool-huge tool-deep \
    lab-live-protected lab-cli-fallback \
    validate-tool check-power-tool grade-worked grade-hurt grade-noeffect \
    grade-nobaseline grade-tooearly grade-tooearly-norun grade-baddirection \
    grade-notarget grade-badcmd grade-field-missing grade-transient-retry grade-transient-grace-over grade-dry-norun \
    score-throttle lock-blocked grade-lock-nondry regression-oldkind; do
  check "$case" python3 "$driver" "$lib" "$case"
done

if [ "$failures" -gt 0 ]; then
  printf '%s failure(s)\n' "$failures" >&2
  exit 1
fi
