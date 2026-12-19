import { describe, expect, it } from "vitest";
import { parseConfig } from "../../plugins/teeny-cortexdb/config.js";

const config = (over: Record<string, unknown> = {}) => ({
  url: "https://api-v1.cortexdb.ai",
  scope: "teeny",
  engineFile: "/state/memory-engine.json",
  masterKeyFile: "/secrets/openhuman.key",
  recall: { agents: { teeny: { budgetTokens: 3000 } }, timeoutMs: 1000 },
  capture: { agents: ["mind"], maxChars: 600, maxInFlight: 2 },
  tools: { agents: ["mind"], resultTokens: 1500, maxStoreChars: 2000 },
  ...over,
});

describe("a cortexdb count read plainly", () => {
  it("refuses a recall timeout Node would clamp to a millisecond", () => {
    expect(parseConfig(config({ recall: { agents: {}, timeoutMs: 2_147_483_647 } })).recall.timeoutMs).toBe(2_147_483_647);
    expect(() => parseConfig(config({ recall: { agents: {}, timeoutMs: 2_147_483_648 } }))).toThrow(/timeoutMs/);
  });
  it("refuses a count too large to be a plain integer", () => {
    expect(() => parseConfig(config({ recall: { agents: { teeny: { budgetTokens: 2 ** 53 } }, timeoutMs: 1000 } }))).toThrow(/budgetTokens/);
  });
});
