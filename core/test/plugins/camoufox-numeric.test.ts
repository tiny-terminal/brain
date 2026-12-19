import { execFileSync } from "node:child_process";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { DRIVER_SCRIPT } from "../../plugins/teeny-camoufox/index.js";

describe("the Camoufox driver's numbers are finite", () => {
  it("refuses NaN and Infinity instead of carrying them into the page", () => {
    const out = execFileSync("python3", ["-I", "-c", `import sys; sys.path.insert(0, ${JSON.stringify(join(DRIVER_SCRIPT, ".."))}); import driver as d
assert d._finite(5, "ms") == 5.0
for bad in [float("nan"), float("inf"), float("-inf"), True, "5", None]:
    try:
        d._finite(bad, "ms")
    except ValueError:
        pass
    else:
        raise AssertionError(bad)
assert d._clip(None) is None
assert d._clip({"x": 1, "y": 2, "width": 30, "height": 40}) == {"x": 1.0, "y": 2.0, "width": 30.0, "height": 40.0}
for bad in [{"x": float("nan"), "y": 0, "width": 1, "height": 1},
            {"x": 0, "y": 0, "width": float("inf"), "height": 1},
            {"x": 0, "y": 0, "width": 0, "height": 1}, "clip", {"x": 0}]:
    try:
        d._clip(bad)
    except ValueError:
        pass
    else:
        raise AssertionError(bad)
print("ok")`], { encoding: "utf8" });
    expect(out.trim()).toBe("ok");
  });
});
