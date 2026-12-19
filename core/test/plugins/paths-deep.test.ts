import { mkdtempSync, realpathSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { realish } from "../../plugins/teeny-guardrails/paths.js";

describe("realish on a deep new path", () => {
  it("resolves more than forty not-yet-existing folders instead of calling them a symbolic link loop", () => {
    const root = mkdtempSync(join(tmpdir(), "teeny-paths-"));
    try {
      const parts = Array.from({ length: 60 }, (_, i) => `d${i}`);
      const deep = join(root, ...parts, "note.txt");
      expect(realish(deep)).toBe(join(realpathSync(root), ...parts, "note.txt"));
    } finally {
      rmSync(root, { recursive: true, force: true });
    }
  });
});
