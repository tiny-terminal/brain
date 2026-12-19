import { describe, expect, it } from "vitest";
import { nativeCap } from "../../src/wallet/program-methods.js";

const cap = (value?: string) => nativeCap({ env: { OPENHUMAN_WALLET_PROGRAM_MAX_NATIVE_LAMPORTS: value } } as never);

describe("the native lamport cap env is read as a plain bounded count", () => {
  it("lowers the cap for an ordinary or zero-padded value", () => {
    expect(cap("1000")).toBe(1000n);
    expect(cap("0".repeat(5000) + "1000")).toBe(1000n);
    expect(cap("0")).toBe(0n);
  });

  it("keeps the fixed cap for an overlong or unplain value", () => {
    expect(cap("9".repeat(5000))).toBe(10_000_000n);
    expect(cap("99999999999")).toBe(10_000_000n);
    expect(cap("-1")).toBe(10_000_000n);
    expect(cap("1e3")).toBe(10_000_000n);
    expect(cap()).toBe(10_000_000n);
  });
});
