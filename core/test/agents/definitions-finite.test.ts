import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { loadAgentDef } from "../../src/agents/definitions.js";

describe("an agent definition's numbers are plain finite ones", () => {
  it("loads plain numbers and refuses inf, nan and negative ones by name", () => {
    const dir = mkdtempSync(join(tmpdir(), "defs-finite-"));
    const def = (extra: string) => {
      const f = join(dir, "mind.toml");
      writeFileSync(f, `id = "mind"\n${extra}\n`);
      return loadAgentDef(dir, f);
    };
    expect(def("temperature = 0.8\nmax_iterations = 40\n[memory_block]\nmax_tokens = 500")).toMatchObject({ temperature: 0.8, maxIterations: 40, memoryBlockMaxTokens: 500 });
    expect(() => def("max_iterations = inf")).toThrow(/max_iterations/);
    expect(() => def("max_iterations = nan")).toThrow(/max_iterations/);
    expect(() => def("max_iterations = -1")).toThrow(/max_iterations/);
    expect(() => def("temperature = inf")).toThrow(/temperature/);
    expect(() => def("[memory_block]\nmax_tokens = -5")).toThrow(/max_tokens/);
  });
});
