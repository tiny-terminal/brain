import { describe, expect, it } from "vitest";
import { ethBalance, hexQuantity } from "../../src/wallet/evm-chain.js";

describe("a node quantity is 0x hex only", () => {
  it("reads hex and refuses decimal, empty, negative and exponent spellings", async () => {
    expect(hexQuantity("0x10")).toBe(16n);
    expect(hexQuantity("0x0")).toBe(0n);
    for (const bad of ["100", "", "-10", "1e3", "0x", " 0x10", 16, null, undefined]) {
      expect(() => hexQuantity(bad), String(bad)).toThrow(/not 0x hex/);
    }
    const rpc = { call: async () => "100" } as never;
    await expect(ethBalance(rpc, "0x0000000000000000000000000000000000000000")).rejects.toThrow(/not 0x hex/);
  });
});
