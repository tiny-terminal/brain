import { describe, expect, it } from "vitest";
import { CortexClient, decodeEvent } from "../../src/memory/cortex.js";

describe("a CortexDB envelope that names a key twice is unreadable", () => {
  it("refuses a repeated id in a v3 or v2 envelope, and reads an ordinary one", () => {
    const v3 = (envelope: string) => ({ content: { text: "hello" }, context: { labels: [`tm:e:00:${envelope}`] } });
    expect(decodeEvent(v3('{"v":3,"id":"a","kind":"learning"}'))).toMatchObject({ id: "a", text: "hello" });
    expect(decodeEvent(v3('{"v":3,"id":"a","id":"b","kind":"learning"}'))).toBeUndefined();
    expect(decodeEvent(v3('{"v":3,"\\u0069d":"a","id":"b","kind":"learning"}'))).toBeUndefined();
    expect(decodeEvent({ content: { text: '{"v":2,"id":"a","text":"hi"}' } })).toMatchObject({ id: "a", text: "hi" });
    expect(decodeEvent({ content: { text: '{"v":2,"id":"a","id":"b","text":"hi"}' } })).toBeUndefined();
  });

  it("refuses a cursor or an answer that names a key twice", async () => {
    const cursor = Buffer.from('{"skip":0,"skip":5}').toString("base64url");
    const client = new CortexClient({ endpoint: "https://cortex.test", fetch: (async () => new Response("{}")) as never });
    await expect(client.listLearnings({ limit: 1, cursor })).rejects.toThrow(/cursor/);
    const dup = new CortexClient({ endpoint: "https://cortex.test", fetch: (async () => new Response('{"ok":true,"ok":false}')) as never });
    await expect(dup.health()).resolves.toBe(false);
    await expect(client.health()).resolves.toBe(true);
  });
});
