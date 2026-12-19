import { describe, expect, it } from "vitest";
import { answer } from "../../src/wallet/routes/debridge.js";

const deps = (text: string) => ({ fetch: async () => new Response(text, { headers: { "content-type": "application/json" } }) }) as never;

describe("a deBridge quote that names a key twice is unreadable", () => {
  it("refuses a repeated field and reads an ordinary quote", async () => {
    await expect(answer({}, deps('{"estimation":{"srcChainTokenInAmount":"5"}}'), { kind: "routes" })).resolves.toEqual({ estimation: { srcChainTokenInAmount: "5" } });
    for (const bad of ['{"tx":1,"tx":2}', '{"estimation":{"a":1,"a":2}}', '{"tx":1,"\\u0074x":2}']) {
      await expect(answer({}, deps(bad), { kind: "routes" }), bad).rejects.toThrow(/not JSON/);
    }
  });
});
