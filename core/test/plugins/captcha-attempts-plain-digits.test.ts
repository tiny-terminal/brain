import { mkdtempSync, rmSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { afterEach, beforeEach, describe, expect, it } from "vitest";
import { buildCaptchaPluginConfig } from "../../src/browser/captcha.js";

describe("TEENY_CAPTCHA_ATTEMPTS", () => {
  let dir: string;
  beforeEach(() => { dir = mkdtempSync(join(tmpdir(), "teeny-captcha-attempts-")); });
  afterEach(() => { rmSync(dir, { recursive: true, force: true }); });
  const attempts = (value?: string) =>
    buildCaptchaPluginConfig({ defs: [], env: value === undefined ? {} : { TEENY_CAPTCHA_ATTEMPTS: value }, openclawDir: dir, credential: () => undefined }).maxAttempts;

  it("a numeric argument is plain digits only", () => {
    expect(attempts()).toBe(3);
    expect(attempts("9")).toBe(9);
    expect(attempts("99")).toBe(10);
    for (const bad of ["9abc", "9.9", "+9", "0x9", "9e0", "-9", "0"]) {
      expect(attempts(bad), bad).toBe(3);
    }
  });
});
