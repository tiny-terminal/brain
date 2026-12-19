import { describe, expect, it } from "vitest";
import { Sealer } from "../../src/config/secrets.js";

describe("a sealed secret opens only from whole canonical base64", () => {
  it("round-trips an ordinary secret", () => {
    const sealer = new Sealer("master-key");
    expect(sealer.open(sealer.seal("hunter2"))).toBe("hunter2");
  });

  it("refuses garbage spliced into the body, not skips it", () => {
    const sealer = new Sealer("master-key");
    const sealed = sealer.seal("hunter2");
    const spliced = sealed.slice(0, 12) + "!! not base64 !!" + sealed.slice(12);
    expect(() => sealer.open(spliced)).toThrow(/not whole base64/);
    expect(() => sealer.open(sealed.replace(/=+$/, ""))).toThrow(/not whole base64|does not open|truncated/);
  });
});
