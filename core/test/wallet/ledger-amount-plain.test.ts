import { describe, expect, it } from "vitest";
import { recordAmount, type LedgerRecord } from "../../src/wallet/ledger.js";

const record = (amountRaw: string) => ({ amountRaw }) as LedgerRecord;

describe("a ledger amount is at most 78 plain digits", () => {
  it("reads an ordinary amount by value, leading zeros included", () => {
    expect(recordAmount(record("42"))).toBe(42n);
    expect(recordAmount(record(" 42 "))).toBe(42n);
    expect(recordAmount(record("9".repeat(78)))).toBe(BigInt("9".repeat(78)));
    expect(recordAmount(record("0".repeat(78) + "1"))).toBe(1n);
    expect(recordAmount(record("0".repeat(5000)))).toBe(0n);
  });

  it("refuses the cap check for a truly overlong or unparseable amount, whatever the cap", () => {
    expect(() => recordAmount(record("9".repeat(79)))).toThrow(/refusing the cap check/);
    expect(() => recordAmount(record("9".repeat(5000)))).toThrow(/refusing the cap check/);
    expect(() => recordAmount(record("-5"))).toThrow(/refusing the cap check/);
  });
});
