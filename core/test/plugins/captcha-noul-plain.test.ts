import { describe, expect, it } from "vitest";
import { grid, pick } from "../../plugins/teeny-captcha/jev.js";

const cells = grid({ x: 0, y: 0, width: 400, height: 400 }, 2);

describe("a tile probability is a plain number in [0, 1]", () => {
  it("picks the best plain probability", () => {
    const got = pick(cells, [0.1, 0.9, 0, 0], 2);
    expect(got.found).toBe(true);
    expect(got.confidence).toBe(0.9);
  });

  it("reads a probability past 1, negative, or unfinite as no evidence", () => {
    for (const bad of [2, Number.POSITIVE_INFINITY, Number.NaN, -1]) {
      const got = pick(cells, [bad, 0.1, 0, 0], 2);
      expect(got.found).toBe(false);
      expect(got.confidence).toBeLessThanOrEqual(1);
    }
  });
});
