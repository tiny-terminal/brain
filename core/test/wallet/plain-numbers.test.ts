import { describe, expect, it } from "vitest";
import { btcStatsBalance, wordCountOf } from "../../src/wallet/wallet-methods.js";

describe("a word count and a BTC figure are plain whole numbers only", () => {
  it("reads plain digits and refuses hex, exponent and list spellings", () => {
    expect(wordCountOf(24)).toBe(24);
    expect(wordCountOf("12")).toBe(12);
    for (const bad of ["0x18", "1.2e1", ["12"], "", " 12", true, null]) {
      expect(Number.isNaN(wordCountOf(bad)), String(bad)).toBe(true);
    }
  });

  it("refuses a fractional, negative or non-finite BTC figure instead of truncating it", () => {
    expect(btcStatsBalance({ chain_stats: { funded_txo_sum: 10, spent_txo_sum: 3 } })).toBe(7n);
    for (const bad of [1.9, -5, Number.NaN, Number.POSITIVE_INFINITY]) {
      expect(() => btcStatsBalance({ chain_stats: { funded_txo_sum: bad } }), String(bad)).toThrow(/not a whole number of satoshis/);
    }
  });
});
