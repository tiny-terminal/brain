import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { ENGINE_FILE, loadEngine } from "../../src/memory/engine.js";

describe("a stored memory engine that names a key twice is not read", () => {
  it("refuses a repeated endpoint or sealed key instead of the last one", () => {
    const dir = mkdtempSync(join(tmpdir(), "engine-"));
    const file = join(dir, ENGINE_FILE);
    writeFileSync(file, '{"engine":"cortexdb","endpoint":"https://cortex.test","scope":"org:1"}');
    expect(loadEngine(dir)).toMatchObject({ endpoint: "https://cortex.test" });
    for (const bad of [
      '{"engine":"cortexdb","endpoint":"https://cortex.test","endpoint":"https://elsewhere.test"}',
      '{"engine":"cortexdb","endpoint":"https://cortex.test","apiKeySealed":"enc2:aa","apiKeySealed":"enc2:bb"}',
      '{"engine":"cortexdb","endpoint":"https://cortex.test","\\u0073cope":"org:1","scope":"org:2"}',
    ]) {
      writeFileSync(file, bad);
      expect(loadEngine(dir), bad).toBeUndefined();
    }
  });
});
