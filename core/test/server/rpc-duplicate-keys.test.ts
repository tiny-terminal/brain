import { describe, expect, it } from "vitest";
import { handleRpc } from "../../src/server/http.js";

describe("an RPC request that names a key twice is a parse error", () => {
  it("runs no handler for a repeated method or params", async () => {
    let ran = 0;
    const opts = {
      registry: new Map([["ping", async () => { ran += 1; return { pong: true }; }]]),
      token: "unused",
      ctx: { log: () => undefined },
    } as never;
    await expect(handleRpc(opts, '{"jsonrpc":"2.0","id":1,"method":"openhuman.ping","params":{}}'))
      .resolves.toMatchObject({ id: 1, result: { pong: true } });
    for (const bad of [
      '{"jsonrpc":"2.0","id":1,"method":"openhuman.ping","method":"openhuman.ping"}',
      '{"jsonrpc":"2.0","id":1,"method":"openhuman.ping","params":{"a":1},"params":{"a":2}}',
      '{"jsonrpc":"2.0","id":1,"\\u006dethod":"openhuman.ping","method":"openhuman.ping"}',
    ]) {
      await expect(handleRpc(opts, bad), bad).resolves.toMatchObject({ id: null, error: { code: -32700 } });
    }
    expect(ran).toBe(1);
  });
});
