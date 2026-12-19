import { describe, expect, it } from "vitest";
import { wakeRecord } from "../../plugins/teeny-guardrails/guard.js";

describe("a wake record that names a field twice narrows nothing", () => {
  it("reads an ordinary record and refuses a repeated kind or streak", () => {
    expect(wakeRecord('{"kind":"quiet","quiet_streak":2,"at":1}')).toEqual({ kind: "quiet", quiet_streak: 2, at: 1 });
    expect(wakeRecord('{"kind":"work","kind":"quiet","quiet_streak":2,"at":1}')).toBeNull();
    expect(wakeRecord('{"kind":"quiet","quiet_streak":0,"\\u0071uiet_streak":2,"at":1}')).toBeNull();
    expect(wakeRecord("null")).toBeNull();
  });
});
