import { describe, expect, it } from "vitest";
import { trustedInstallAt } from "../../src/gateway/otel.js";

describe("a plugin report that names a key twice is untrusted", () => {
  it("trusts an ordinary report and refuses a repeated trust, version or id", () => {
    const good = '{"plugin":{"id":"diagnostics-otel","trustedOfficialInstall":true,"version":"1.2.3"}}';
    expect(trustedInstallAt(good, "1.2.3")).toBe(true);
    for (const bad of [
      '{"plugin":{"id":"diagnostics-otel","trustedOfficialInstall":false,"trustedOfficialInstall":true,"version":"1.2.3"}}',
      '{"plugin":{"id":"diagnostics-otel","trustedOfficialInstall":true,"version":"9.9.9","version":"1.2.3"}}',
      '{"plugin":{"id":"other","\\u0069d":"diagnostics-otel","trustedOfficialInstall":true,"version":"1.2.3"}}',
    ]) {
      expect(trustedInstallAt(bad, "1.2.3"), bad).toBe(false);
    }
  });
});
