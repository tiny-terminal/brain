import { describe, expect, it } from "vitest";
import { parseArgs } from "../../scripts/migrate-keyring.js";

const base = ["--old-state", "a.json", "--old-workspace", "old", "--old-master-key-file", "old.key", "--new-state-dir", "new"];

describe("a migration flag given twice is refused", () => {
  it("does not migrate from, or write to, whichever value was named last", () => {
    expect(parseArgs(base)).toMatchObject({ oldState: "a.json", newStateDir: "new" });
    expect(() => parseArgs([...base, "--old-state", "b.json"])).toThrow(/--old-state is given twice/);
    expect(() => parseArgs([...base, "--new-state-dir", "elsewhere"])).toThrow(/--new-state-dir is given twice/);
    expect(() => parseArgs([...base, "--check", "--check"])).not.toThrow();
  });
});
