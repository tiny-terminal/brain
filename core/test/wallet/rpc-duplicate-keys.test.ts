import { describe, expect, it } from "vitest";
import { jsonRpc } from "../../src/wallet/rpc.js";

const deps = (text: string) => ({ fetch: async () => new Response(text, { headers: { "content-type": "application/json" } }) }) as never;

describe("a node answer that names a key twice is unreadable", () => {
  it("refuses a repeated result or value, and reads an ordinary answer", async () => {
    await expect(jsonRpc(deps('{"jsonrpc":"2.0","id":1,"result":{"value":5}}'), "https://node.example/x", "getBalance", [])).resolves.toEqual({ value: 5 });
    for (const bad of [
      '{"result":1,"result":2}',
      '{"result":{"value":5,"value":6}}',
      '{"result":1,"\\u0072esult":2}',
    ]) {
      await expect(jsonRpc(deps(bad), "https://node.example/x", "getBalance", []), bad).rejects.toThrow(/not JSON/);
    }
    await expect(jsonRpc(deps('{"result":"{\"value\":5,\"value\":6}"}'), "https://node.example/x", "m", [])).resolves.toEqual('{"value":5,"value":6}');
  });
});
