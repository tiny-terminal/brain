import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { readyPid } from "../../src/gateway/supervisor.js";

describe("a guardrails ready file that names its pid twice proves nothing", () => {
  it("refuses a repeated pid instead of proving the last one", () => {
    const file = join(mkdtempSync(join(tmpdir(), "ready-")), "ready.json");
    writeFileSync(file, '{"pid":4242}');
    expect(readyPid(file)).toBe(4242);
    for (const bad of ['{"pid":4242,"pid":1}', '{"pid":4242,"\\u0070id":1}', '{"pid":9007199254740993}']) {
      writeFileSync(file, bad);
      expect(readyPid(file), bad).toBeUndefined();
    }
  });
});
