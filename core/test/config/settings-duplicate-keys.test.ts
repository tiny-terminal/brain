import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { SettingsStore } from "../../src/config/store.js";

describe("a settings file that names a key twice is not read", () => {
  it("falls back to empty settings instead of the last credential or timeout", () => {
    const dir = mkdtempSync(join(tmpdir(), "settings-"));
    const file = join(dir, "core-settings.json");
    writeFileSync(file, '{"agentTimeoutSecs":300,"credentials":{"p":{"tokenSealed":"enc2:aa","active":true}}}');
    expect(new SettingsStore(dir, undefined).agentTimeoutSecs).toBe(300);
    for (const bad of [
      '{"agentTimeoutSecs":300,"agentTimeoutSecs":99999}',
      '{"credentials":{"p":{"tokenSealed":"enc2:aa","tokenSealed":"enc2:bb","active":true}}}',
      '{"localAi":{"runtimeEnabled":false,"runtimeEnabled":true}}',
    ]) {
      writeFileSync(file, bad);
      const store = new SettingsStore(dir, undefined);
      expect(store.agentTimeoutSecs, bad).toBe(120);
      expect(store.snapshot.credentials, bad).toEqual({});
      expect(store.snapshot.localAi.runtimeEnabled, bad).toBe(false);
    }
  });
});
