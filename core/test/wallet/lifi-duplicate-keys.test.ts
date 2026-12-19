import { describe, expect, it } from "vitest";
import { answer, errorMessage } from "../../src/wallet/routes/lifi.js";

const deps = (text: string) => ({ fetch: async () => new Response(text, { headers: { "content-type": "application/json" } }) }) as never;
const call = { kind: "swap", body: { chainId: 1, tokenIn: "0x0000000000000000000000000000000000000001", tokenOut: "0x0000000000000000000000000000000000000002", tokenInAmount: "5", senderAddress: "0x0000000000000000000000000000000000000003", tokenOutRecipient: "0x0000000000000000000000000000000000000003" } } as never;
const quote = '{"action":{"fromChainId":1},"transactionRequest":{"to":"0xabc","data":"0x","value":"0"}}';

describe("a LI.FI quote that names a key twice is unreadable", () => {
  it("refuses a repeated transaction or value, and reads an ordinary quote", async () => {
    await expect(answer({}, deps(quote), call)).resolves.toMatchObject({ provider: "lifi", tx: { to: "0xabc", value: "0" } });
    for (const bad of [
      '{"action":{"fromChainId":1},"transactionRequest":{"to":"0xabc","value":"0"},"transactionRequest":{"to":"0xdef","value":"9"}}',
      '{"action":{"fromChainId":1},"transactionRequest":{"to":"0xabc","value":"0","value":"9"}}',
      '{"action":{"fromChainId":1},"transactionRequest":{"to":"0xabc","\\u0076alue":"9","value":"0"}}',
    ]) {
      await expect(answer({}, deps(bad), call), bad).rejects.toThrow(/not JSON/);
    }
    expect(errorMessage(500, '{"message":"first","message":"second"}')).toBe("LI.FI answered HTTP 500");
  });
});
