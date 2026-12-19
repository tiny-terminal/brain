import { describe, expect, it } from "vitest";
import { lamportsOf, solBalance } from "../../src/wallet/solana-chain.js";

describe("a Solana balance is plain lamports only", () => {
  it("reads plain digits and refuses hex, empty, negative and fractional spellings", async () => {
    expect(lamportsOf("9007199254740993")).toBe(9007199254740993n);
    expect(lamportsOf(5)).toBe(5n);
    for (const bad of ["0x10", "", "-5", "1e3", "1.5", 1.5, -5, "18446744073709551616", null]) {
      expect(() => lamportsOf(bad), String(bad)).toThrow(/not a whole number of lamports/);
    }
    const rpc = { callExact: async () => ({ value: "0x10" }) } as never;
    await expect(solBalance(rpc, "11111111111111111111111111111111")).rejects.toThrow(/not a whole number of lamports/);
  });
});
