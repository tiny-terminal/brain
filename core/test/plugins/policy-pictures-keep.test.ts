import { describe, expect, it } from "vitest";
import { parsePolicy } from "../../plugins/teeny-guardrails/policy.js";
import { makeFixture } from "./fixture.js";

describe("picturesKeep is a plain positive count", () => {
  it("keeps an absent or plain value and refuses a negative, fractional or non-finite one", () => {
    const good = () => JSON.parse(JSON.stringify(makeFixture().policy)) as Record<string, unknown>;
    expect(parsePolicy({ policy: good() }).picturesKeep).toBe(24);
    expect(parsePolicy({ policy: { ...good(), picturesKeep: 5 } }).picturesKeep).toBe(5);
    for (const bad of [-1, 0, 1.5, Number.NaN, Number.POSITIVE_INFINITY, "5"]) {
      expect(() => parsePolicy({ policy: { ...good(), picturesKeep: bad } }), String(bad)).toThrow(/picturesKeep/);
    }
  });
});
