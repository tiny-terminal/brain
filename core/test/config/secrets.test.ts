import { describe, expect, it } from "vitest";
import { Sealer } from "../../src/config/secrets.js";

const KEY = "00112233445566778899aabbccddeeff00112233445566778899aabbccddeeff";

describe("the master key", () => {
  it("seals and opens under the 64 hex characters bin/spine mints", () => {
    const sealer = new Sealer(` ${KEY}\n`);
    expect(sealer.open(sealer.seal("a secret"))).toBe("a secret");
  });

  it("refuses a torn or wrong key file instead of sealing under a guessable string", () => {
    for (const bad of ["", "x", KEY.slice(0, 63), `${KEY}0`, `${KEY.slice(0, 63)}g`, "correct horse battery staple"]) {
      expect(() => new Sealer(bad)).toThrow("64 hex");
    }
  });
});
