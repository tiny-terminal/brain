import { describe, expect, it } from "vitest";
import { checkSimulation } from "../../src/wallet/solana-program.js";

describe("a simulated native debit is plain lamports only", () => {
  it("refuses a negative, empty, hex or padded debit instead of reading it as BigInt() would", () => {
    expect(() => checkSimulation([], { debits: [], nativeDebitLamports: "5000", tokenAccounts: [] })).not.toThrow();
    for (const bad of ["-5000", "", "0x10", " 5000 ", "+5000", "18446744073709551616", "9".repeat(5000)]) {
      expect(() => checkSimulation([], { debits: [], nativeDebitLamports: bad, tokenAccounts: [] }), bad)
        .toThrow(/native debit is not a plain lamport count/);
    }
  });
});
