import { describe, expect, it } from "vitest";
import { countReplies } from "../../plugins/teeny-guardrails/exec.js";

describe("a broker call that names its verb twice counts as a reply of every channel", () => {
  it("counts a duplicated do inline and through a cat file", () => {
    expect(countReplies(`bin/teeny do '{"do":"reply_x","text":"hi"}'`, "/r")).toEqual({ x: 1, mail: 0 });
    expect(countReplies(`bin/teeny do '{"do":"reply_x","do":"post_x","text":"hi"}'`, "/r")).toEqual({ x: 1, mail: 1 });
    expect(countReplies(`bin/teeny do '{"do":"post_x","do":"post_x","text":"hi"}'`, "/r")).toEqual({ x: 1, mail: 1 });
    expect(countReplies("bin/teeny do \"$(cat body.json)\"", "/r", () => '{"do":"reply_mail","do":"post_x"}')).toEqual({ x: 1, mail: 1 });
  });
});
