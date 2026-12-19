import { describe, expect, it } from "vitest";
import { Automations } from "../../src/cron/automations.js";

const answering = (stdout: string) => new Automations("openclaw", {}, async () => ({ code: 0, stdout, stderr: "" }));

describe("an automations answer that names a key twice is unreadable", () => {
  it("refuses a repeated job id or enabled flag instead of the last one", async () => {
    await expect(answering('{"jobs":[{"id":"a","enabled":true}]}').list()).resolves.toMatchObject([{ id: "a" }]);
    for (const bad of [
      '{"jobs":[{"id":"a","id":"b","enabled":true}]}',
      '{"jobs":[{"id":"a","enabled":false,"enabled":true}]}',
      '{"jobs":[{"id":"a","\\u0065nabled":false,"enabled":true}]}',
    ]) {
      await expect(answering(bad).list(), bad).rejects.toThrow(/printed no JSON/);
    }
    await expect(answering('{"enabled":false,"enabled":true}').configGet("cron.enabled")).rejects.toThrow(/key twice/);
    await expect(answering("plain text").configGet("cron.name")).resolves.toBe("plain text");
  });
});
