import { describe, expect, it } from "vitest";
import { parseConfig } from "../../plugins/teeny-camoufox/index.js";

describe("picturesKeep is a plain positive count", () => {
  it("takes a whole count and falls back on an infinite or fractional one", () => {
    const base = { agents: ["operator"], python: "/opt/python", profileDir: "/p", denyFile: "/deny" };
    expect(parseConfig({ ...base, picturesKeep: 5 }).picturesKeep).toBe(5);
    expect(parseConfig({ ...base, picturesKeep: Number.POSITIVE_INFINITY }).picturesKeep).toBe(24);
    expect(parseConfig({ ...base, picturesKeep: 2.5 }).picturesKeep).toBe(24);
    expect(parseConfig(base).picturesKeep).toBe(24);
  });
});
