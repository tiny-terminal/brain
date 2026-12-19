import { describe, expect, it } from "vitest";
import { buildRegistry } from "../../src/server/registry.js";
import type { RpcMethods } from "../../src/server/types.js";

const handler = async (): Promise<string> => "ok";

describe("buildRegistry", () => {
  it("serves plain method names and refuses a duplicate", () => {
    expect([...buildRegistry([{ ping: handler }]).keys()]).toEqual(["ping"]);
    expect(() => buildRegistry([{ ping: handler }, { ping: handler }])).toThrow("served by two modules");
  });

  it("refuses a name that is not a plain method name, at startup", () => {
    // Served as `openhuman.<name>`: an empty or dotted name would answer to
    // a method nobody meant to expose, or to none at all.
    expect(() => buildRegistry([{ "": handler }])).toThrow("not a plain method name");
    expect(() => buildRegistry([{ "openhuman.ping": handler }])).toThrow("not a plain method name");
    expect(() => buildRegistry([{ " ping": handler }])).toThrow("not a plain method name");
  });

  it("refuses an entry with no handler function, at startup", () => {
    const broken = { ping: undefined } as unknown as RpcMethods;
    expect(() => buildRegistry([broken])).toThrow("has no handler function");
  });
});
