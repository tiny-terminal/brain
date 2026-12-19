import { describe, expect, it } from "vitest";
import { packageVersion } from "../../src/gateway/cli.js";

describe("the pinned version is named once", () => {
  it("reads an ordinary package file and refuses a repeated version", () => {
    expect(packageVersion('{"name":"openclaw","version":"2026.11.10"}')).toBe("2026.11.10");
    expect(packageVersion('{"version":"1.0.0","version":"2026.11.10"}')).toBeUndefined();
    expect(packageVersion('{"\\u0076ersion":"1.0.0","version":"2026.11.10"}')).toBeUndefined();
    expect(packageVersion('{"name":"openclaw"}')).toBeUndefined();
    expect(packageVersion("not json")).toBeUndefined();
  });
});
