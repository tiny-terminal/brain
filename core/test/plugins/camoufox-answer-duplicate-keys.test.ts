import { describe, expect, it } from "vitest";
import { answerLine } from "../../plugins/teeny-camoufox/transport.js";

describe("a driver answer that names a field twice settles nothing", () => {
  it("reads an ordinary answer and refuses a repeated id or ok, and a non-object line", () => {
    expect(answerLine('{"id":1,"ok":true}')).toEqual({ id: 1, ok: true });
    expect(answerLine('{"id":1,"id":2,"ok":true}')).toBeUndefined();
    expect(answerLine('{"id":1,"ok":false,"\\u006fk":true}')).toBeUndefined();
    expect(answerLine("null")).toBeUndefined();
    expect(answerLine("[1]")).toBeUndefined();
  });
});
