import { describe, expect, it } from "vitest";
import { buyerCostMicro } from "../../src/gateway/meter.js";

describe("the buyer-cost header is plain digits only", () => {
  it("reads a plain micro cost and refuses Number()'s wider reading", () => {
    expect(buyerCostMicro("232")).toBe(232);
    expect(buyerCostMicro("0")).toBe(0);
    for (const bad of ["1e6", "0x10", "1.5", "", "+5", "-5", "9".repeat(16), undefined]) {
      expect(buyerCostMicro(bad), String(bad)).toBeUndefined();
    }
  });
});
