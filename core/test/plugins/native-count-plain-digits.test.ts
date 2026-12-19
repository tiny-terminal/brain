import { mkdirSync, mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { NativeState } from "../../plugins/teeny-guardrails/native.js";

describe("a native playbook's day count", () => {
  let dir: string;
  beforeEach(() => { dir = mkdtempSync(join(tmpdir(), "teeny-native-count-")); });
  afterEach(() => { rmSync(dir, { recursive: true, force: true }); });

  it("a numeric argument is plain digits only", () => {
    const state = new NativeState(dir, () => Date.parse("2026-11-27T12:00:00Z"));
    expect(state.taken("pb")).toBe(0);
    mkdirSync(join(dir, "act", "pb"), { recursive: true });
    const file = join(dir, "act", "pb", "2026-11-27");
    writeFileSync(file, "3\n");
    expect(state.taken("pb")).toBe(3);
    for (const bad of ["3abc\n", "3.9\n", "+3\n", "-1\n", "\n"]) {
      writeFileSync(file, bad);
      expect(state.taken("pb"), bad.trim()).toBe(Number.POSITIVE_INFINITY);
    }
  });
});
