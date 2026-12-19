import { describe, expect, it } from "vitest";
import { parseAgentJson } from "../../src/gateway/client.js";

describe("an agent answer that names a key twice is bad output", () => {
  it("refuses a repeated ok, final or escaped final, and reads an ordinary answer", () => {
    expect(parseAgentJson('{"ok":true,"final":"done","costUsd":0.5}')).toMatchObject({ text: "done", costUsd: 0.5 });
    for (const bad of [
      '{"ok":false,"ok":true,"final":"done"}',
      '{"final":"first","final":"second"}',
      '{"\\u0066inal":"first","final":"second"}',
      '{"result":{"payloads":[{"text":"a","text":"b"}]}}',
    ]) {
      expect(() => parseAgentJson(bad), bad).toThrow(/not JSON/);
    }
    expect(parseAgentJson('{"final":"done","costUsd":1e999}')).toEqual({ text: "done" });
  });
});
