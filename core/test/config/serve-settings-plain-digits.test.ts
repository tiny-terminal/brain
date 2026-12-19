import { describe, expect, it } from "vitest";
import { serveSettings } from "../../src/config/paths.js";

describe("serveSettings port", () => {
  it("a numeric argument is plain digits only", () => {
    expect(serveSettings({}).port).toBe(7788);
    expect(serveSettings({ OPENHUMAN_CORE_PORT: "9000" }).port).toBe(9000);
    expect(serveSettings({ OPENHUMAN_CORE_PORT: "0" }).port).toBe(0);
    for (const bad of ["0x1f90", "1e3", "+7788", "7788.0", "65536", "-1", "9".repeat(5000)]) {
      expect(() => serveSettings({ OPENHUMAN_CORE_PORT: bad }), bad.slice(0, 20)).toThrow(/not a port/);
    }
  });
});
