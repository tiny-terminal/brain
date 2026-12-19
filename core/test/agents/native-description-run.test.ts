// Only a playbook whose own run is native gets a shell agent: the line
// inside a description string is words about running, not the run itself.
import { mkdirSync, mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { loadNativeDefs } from "../../src/agents/native.js";
import { REPO } from "../helpers.js";

describe("a native line inside a description", () => {
  it("makes no agent, and is no error either", () => {
    const dir = mkdtempSync(join(tmpdir(), "native-desc-"));
    mkdirSync(join(dir, "playbooks"), { recursive: true });
    writeFileSync(
      join(dir, "playbooks", "quoted.md"),
      '+++\ndescription = """\nrun = "native"\n"""\noutput = "post"\n+++\nDo it.\n',
    );
    writeFileSync(join(dir, "playbooks", "real.md"), '+++\ndescription = "x"\noutput = "post"\nrun = "native"\n+++\nDo it.\n');
    const got = loadNativeDefs(dir, REPO);
    expect(got.defs.map((d) => d.id)).toEqual(["pb-real"]);
    expect(got.errors).toEqual({});
  });
});
