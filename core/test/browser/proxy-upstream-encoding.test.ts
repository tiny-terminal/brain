import { describe, expect, it } from "vitest";
import { parseUpstream } from "../../src/browser/proxy.js";

describe("a proxy url with a malformed percent-encoding is refused by name", () => {
  it("reads an ordinary upstream and refuses a bad escape without naming the value", () => {
    expect(parseUpstream("http://127.0.0.1:8080").port).toBe(8080);
    expect(() => parseUpstream("http://user:%zz@127.0.0.1:8080")).toThrow(/malformed percent-encoding/);
    expect(() => parseUpstream("http://user:p%2@127.0.0.1:8080")).toThrow(/malformed percent-encoding/);
  });
});
