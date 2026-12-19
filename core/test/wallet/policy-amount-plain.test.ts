import { describe, expect, it } from "vitest";
import { checkDeclared, evaluateTransfer, mintAmount, type WalletPolicy } from "../../src/wallet/policy.js";

const policy = { automationEnabled: true, applyToInteractive: true, accounts: {}, assets: [{ chain: "evm", symbol: "USDC", perTxMaxRaw: 1000n }] } as WalletPolicy;
const quote = (amountRaw: string) => ({ quoteId: "q", chain: "evm", assetSymbol: "USDC", toAddress: "0xabc", amountRaw });

describe("a policy amount is at most 78 plain digits", () => {
  it("passes an ordinary amount and refuses an overlong one by name", () => {
    expect(() => evaluateTransfer(policy, quote("500"), [], 0)).not.toThrow();
    expect(() => evaluateTransfer(policy, quote("9".repeat(5000)), [], 0)).toThrow(/not an integer/);
    expect(() => evaluateTransfer(policy, quote("9".repeat(79)), [], 0)).toThrow(/not an integer/);
    expect(() => evaluateTransfer(policy, quote("0".repeat(78) + "1"), [], 0)).not.toThrow();
  });

  it("accepts the EVM u256 maximum and refuses one past it, even with no cap", () => {
    const capless = { ...policy, assets: [{ chain: "evm", symbol: "USDC" }] } as WalletPolicy;
    const max = (1n << 256n) - 1n;
    expect(() => evaluateTransfer(capless, quote(max.toString()), [], 0)).not.toThrow();
    expect(() => evaluateTransfer(capless, quote((max + 1n).toString()), [], 0)).toThrow(/u256/);
    expect(() => evaluateTransfer(capless, quote("0".repeat(10) + (max + 1n).toString()), [], 0)).toThrow(/u256/);
  });

  it("reads an overlong mint total as the huge sentinel and refuses an overlong debit", () => {
    expect(mintAmount({ mint: "m", amountRaw: "42" })).toBe(42n);
    expect(mintAmount({ mint: "m", amountRaw: "9".repeat(5000) })).toBe(10n ** 78n);
    expect(mintAmount({ mint: "m", amountRaw: "9".repeat(79) })).toBeGreaterThan(mintAmount({ mint: "m", amountRaw: "9".repeat(78) }));
    expect(mintAmount({ mint: "m", amountRaw: "0".repeat(78) + "1" })).toBe(1n);
    expect(() => checkDeclared({ totals: [] }, [{ mint: "m", amountRaw: "42" }])).not.toThrow();
    expect(() => checkDeclared({ totals: [] }, [{ mint: "m", amountRaw: "0".repeat(78) + "1" }])).not.toThrow();
    expect(() => checkDeclared({ totals: [] }, [{ mint: "m", amountRaw: "9".repeat(5000) }])).toThrow(/not a whole number/);
  });
});
