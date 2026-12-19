import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { DEFAULT_AGENT_TIMEOUT_SECS, SettingsStore } from "../../src/config/store.js";

describe("a torn agent timeout in the settings file", () => {
  it.each(['{"agentTimeoutSecs":1e999}', '{"agentTimeoutSecs":"900"}', '{"agentTimeoutSecs":-5}', '{"agentTimeoutSecs":0}'])(
    "falls back to the default, not the torn value (%s)",
    (text) => {
      const dir = mkdtempSync(join(tmpdir(), "store-"));
      writeFileSync(join(dir, "core-settings.json"), text);
      expect(new SettingsStore(dir, undefined).agentTimeoutSecs).toBe(DEFAULT_AGENT_TIMEOUT_SECS);
    },
  );

  it("keeps a real stored timeout", () => {
    const dir = mkdtempSync(join(tmpdir(), "store-"));
    writeFileSync(join(dir, "core-settings.json"), '{"agentTimeoutSecs":900}');
    expect(new SettingsStore(dir, undefined).agentTimeoutSecs).toBe(900);
  });
});
