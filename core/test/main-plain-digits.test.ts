import { describe, expect, it } from "vitest";
import { compactionTrigger, meterPort } from "../src/main.js";

describe("plain-digit numbers in main", () => {
  it("a numeric argument is plain digits only", () => {
    expect(compactionTrigger({})).toBe(100_000);
    expect(compactionTrigger({ TEENY_COMPACTION_TRIGGER_TOKENS: "50000" })).toBe(50_000);
    for (const bad of ["5e4", "0xc350", "+50000", "50000.0", "40000"]) {
      expect(() => compactionTrigger({ TEENY_COMPACTION_TRIGGER_TOKENS: bad }), bad).toThrow(/must be an integer above/);
    }
    expect(meterPort({})).toBeGreaterThan(0);
    expect(meterPort({ TEENY_METER_PORT: "9000" })).toBe(9000);
    for (const bad of ["0x1f90", "1e3", "+9000", "9000.0", "0", "65536", "nope"]) {
      expect(() => meterPort({ TEENY_METER_PORT: bad }), bad).toThrow(/not a port/);
    }
  });
});
