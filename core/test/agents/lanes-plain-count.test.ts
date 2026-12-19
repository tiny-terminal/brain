// A daily token cap is read plainly: a count past the safe integers cannot
// be said by a JS number (9007199254740993 arrives as ...992, 1e30 is an
// integer with no plain reading), so it is refused, not logged against.
// The plain-integer form is refused by the TOML parser itself; the float
// forms reach count(), which refuses them by name.
import { describe, expect, it } from "vitest";
import { parseLanesToml } from "../../src/agents/lanes.js";

const lane = (extra: string) => `[[lane]]\nid = "free"\nmatch = ["agent:mind:*"]\n${extra}\n`;

describe("a lane cap read plainly", () => {
  it("refuses a cap a number cannot say plainly", () => {
    expect(() => parseLanesToml(lane("daily_tokens = 9007199254740993"))).toThrow(/Invalid TOML document: integer value/);
    expect(() => parseLanesToml(lane("daily_tokens = 9007199254740992.0"))).toThrow(/daily_tokens must be a positive integer/);
    expect(() => parseLanesToml(lane("thread_daily_tokens = 1e30"))).toThrow(/thread_daily_tokens must be a positive integer/);
  });

  it("keeps a plain cap as written", () => {
    const lanes = parseLanesToml(lane("daily_tokens = 9007199254740991\nthread_daily_tokens = 10"));
    expect(lanes[0]?.dailyTokens).toBe(9007199254740991);
    expect(lanes[0]?.threadDailyTokens).toBe(10);
  });
});
