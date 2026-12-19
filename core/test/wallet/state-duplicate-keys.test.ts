import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { readJsonFile } from "../../src/wallet/util.js";

describe("a wallet state file that names a key twice is damage", () => {
  it("refuses a repeated spent figure instead of reading its last value", () => {
    const file = join(mkdtempSync(join(tmpdir(), "wallet-state-")), "state.json");
    writeFileSync(file, '{"spentRaw":"5","note":"{\"spentRaw\":\"9\"}"}');
    expect(readJsonFile(file)).toMatchObject({ spentRaw: "5" });
    for (const bad of ['{"spentRaw":"5","spentRaw":"0"}', '{"spentRaw":"5","\\u0073pentRaw":"0"}']) {
      writeFileSync(file, bad);
      expect(() => readJsonFile(file), bad).toThrow(/names a key twice/);
    }
  });
});
