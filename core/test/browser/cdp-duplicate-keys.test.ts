import { describe, expect, it } from "vitest";
import { listTargets, resolveTabRef } from "../../src/browser/cdp.js";

const answering = (text: string) => (async () => new Response(text, { headers: { "content-type": "application/json" } })) as never;

describe("a tab list that names a key twice is unreadable", () => {
  it("refuses a repeated tab id or debugger address instead of the last one", async () => {
    await expect(listTargets("http://127.0.0.1:9222", answering('[{"id":"abc123","type":"page","url":"https://example.test"}]')))
      .resolves.toMatchObject([{ id: "abc123" }]);
    for (const bad of [
      '[{"id":"abc123","id":"def456","type":"page","url":"https://example.test"}]',
      '[{"id":"abc123","type":"page","url":"https://example.test","webSocketDebuggerUrl":"ws://127.0.0.1:9222/a","webSocketDebuggerUrl":"ws://127.0.0.1:9222/b"}]',
      '[{"id":"abc123","\\u0074ype":"other","type":"page","url":"https://example.test"}]',
    ]) {
      await expect(listTargets("http://127.0.0.1:9222", answering(bad)), bad).rejects.toThrow(/names a key twice/);
    }
  });

  it("does not flag sibling tabs that each carry their own id", async () => {
    await expect(listTargets("http://127.0.0.1:9222", answering('[{"id":"abc123","type":"page","url":"https://example.test"},{"id":"def456","type":"page","url":"https://other.test"}]')))
      .resolves.toMatchObject([{ id: "abc123" }, { id: "def456" }]);
  });

  it("falls back to the raw reference when the alias answer names a key twice", async () => {
    const tabs = (json: string) => ({ cmd: "/bin/sh", args: ["-c", `echo '${json}'`], profile: "teeny" });
    await expect(resolveTabRef("http://127.0.0.1:1", "t1", tabs('{"tabs":[{"tabId":"t1","targetId":"ABC123"}]}'))).resolves.toBe("ABC123");
    await expect(resolveTabRef("http://127.0.0.1:1", "t1", tabs('{"tabs":[{"tabId":"t1","targetId":"ABC123","targetId":"DEF456"}]}'))).resolves.toBe("t1");
  });
});
