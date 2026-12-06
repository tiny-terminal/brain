#!/usr/bin/env bash
# Tests for the `tool` outcome check (bin/lib/cycle_check.py, bin/lib/evolve_outcomes.py;
# docs/evolve.md, "Outcomes"), offline: a scratch root with a fixture tool that
# prints JSON by FIXTURE_MODE, and the real cycle_check graded against it.
# The logic is exercised through the real module, not a copy: grade_tool runs
# the fixture with no shell, tool_verdict scores one reading, grade_one grades
# a merged change on it, and grades_lock keeps two daily grades from running
# at once. An old-kind check in an empty state still grades no-data.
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
mkdir -p "$root/home/tools/fixture" "$root/state" "$root/secrets"
: >"$root/secrets/evolve.env"

cat >"$root/home/tools/fixture/run.py" <<'TOOL'
#!/usr/bin/env python3
"""A tool the grade reads: its JSON by FIXTURE_MODE."""
import json, os, sys, time
mode = os.environ.get("FIXTURE_MODE", "ok")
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
elif mode == "touch":
    open(os.environ["FIXTURE_SENTINEL"], "w").write("ran")
    print(json.dumps({"max_step": 1}))
else:
    print(json.dumps({"max_step": 12}))
TOOL
chmod +x "$root/home/tools/fixture/run.py"

# The tests' clock: 2026-12-06 12:00 UTC, so a merge 8 days ago is due and
# one 3 days ago is too-early on a 7 day goal.
export TEENY_ROOT="$root" TEENY_STATE="$root/state" TEENY_SECRETS="$root/secrets" \
  EVOLVE_NOW=1796558400 DRY_RUN=1

driver="$scratch/driver.py"
cat >"$driver" <<'PY'
import json, os, subprocess, sys, time
sys.path.insert(0, sys.argv[1])
import cycle_check as cc
import evolve

ecfg = evolve.load_config()
now = evolve.now()
DAY = 86400.0

def check(**over):
    got = {"kind": "tool", "cmd": "home/tools/fixture/run.py stats --days 7",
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
    os.environ["FIXTURE_MODE"] = "nested"
    eq(cc.grade_tool(check(field="summary.max_step")), (9.0, None), case)
elif case == "tool-exit3":
    os.environ["FIXTURE_MODE"] = "exit3"
    eq(cc.grade_tool(check()), (None, "tool exit 3"), case)
elif case == "tool-badjson":
    os.environ["FIXTURE_MODE"] = "badjson"
    eq(cc.grade_tool(check()), (None, "field max_step missing"), case)
elif case == "tool-missing":
    os.environ["FIXTURE_MODE"] = "missing"
    eq(cc.grade_tool(check()), (None, "field max_step missing"), case)
elif case == "tool-nonnumber":
    os.environ["FIXTURE_MODE"] = "nonnumber"
    eq(cc.grade_tool(check()), (None, "field max_step missing"), case)
elif case == "tool-disallowed":
    eq(cc.grade_tool(check(cmd="/bin/sh -c 'id'")), (None, "cmd not allowed"), case)
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py a; id")), (None, "cmd not allowed"), case)
    eq(cc.grade_tool(check(cmd="home/tools/fixture/run.py ../../x")), (None, "cmd not allowed"), case)
    eq(cc.grade_tool(check(field="")), (None, "field missing"), case)
elif case == "tool-timeout":
    os.environ["CYCLE_TOOL_TIMEOUT"] = "2"
    os.environ["FIXTURE_MODE"] = "sleep"
    t0 = time.time()
    eq(cc.grade_tool(check()), (None, "timeout"), case)
    assert time.time() - t0 < 10, "timeout took too long"
elif case == "verdicts":
    eq(cc.tool_verdict("fall", 12, 47, 30), "worked", case)
    eq(cc.tool_verdict("fall", 40, 47, 30), "no-effect", case)
    eq(cc.tool_verdict("fall", 50, 47, 30), "hurt", case)
    eq(cc.tool_verdict("rise", 40, 10, 30), "worked", case)
    eq(cc.tool_verdict("rise", 20, 10, 30), "no-effect", case)
    eq(cc.tool_verdict("rise", 5, 10, 30), "hurt", case)
    eq(cc.tool_verdict("fall", 12, None, 30), "worked", case)
    eq(cc.tool_verdict("fall", 40, None, 30), "no-effect", case)
    eq(cc.tool_verdict("rise", 5, None, 30), "no-effect", case)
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
    os.environ["FIXTURE_MODE"] = "touch"
    os.environ["FIXTURE_SENTINEL"] = os.environ["TEENY_ROOT"] + "/sentinel"
    c = {"pr_number": 1, "merged_at": evolve.iso(now - 12 * 3600)}
    r = cc.grade_one(ecfg, c, goal(check=check(cmd="home/tools/fixture/run.py")), now)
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
    tool-disallowed tool-timeout verdicts grade-worked grade-hurt grade-noeffect \
    grade-nobaseline grade-tooearly grade-tooearly-norun grade-baddirection \
    grade-notarget grade-badcmd lock-blocked regression-oldkind; do
  check "$case" python3 "$driver" "$lib" "$case"
done

if [ "$failures" -gt 0 ]; then
  printf '%s failure(s)\n' "$failures" >&2
  exit 1
fi
