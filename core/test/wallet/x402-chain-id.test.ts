import { describe, expect, it } from "vitest";
import { siwxChainIds } from "../../src/wallet/x402.js";

describe("a sign-in chain id is bounded plain digits only", () => {
  it("keeps exact ids and drops ones Number() would round or overflow", () => {
    expect(siwxChainIds([
      { chainId: "eip155:1", type: "eip191" },
      { chainId: "eip155:8453", type: "eip191" },
      { chainId: "eip155:9007199254740993", type: "eip191" },
      { chainId: `eip155:${"9".repeat(400)}`, type: "eip191" },
      { chainId: "solana:abc", type: "ed25519" },
    ])).toEqual([1, 8453]);
  });
});
