import { describe, expect, it } from "vitest";
import { slip10Ed25519 } from "../../src/wallet/derive.js";

describe("a derivation path index is plain digits only", () => {
  const seed = Buffer.from("000102030405060708090a0b0c0d0e0f", "hex");

  it("derives the named index and refuses Number()'s wider reading", () => {
    expect(Buffer.from(slip10Ed25519(seed, "m/0'")).toString("hex")).toBe(
      "68e0fe46dfb67e368c75379acec591dad19df3cde26e63b93a8e704f1dade7a3",
    );
    for (const bad of ["m/0x10'", "m/1e2'", "m/'", "m/+1'", "m/ 1 '", "m/2147483648'"]) {
      expect(() => slip10Ed25519(seed, bad), bad).toThrow("bad derivation path");
    }
  });
});
