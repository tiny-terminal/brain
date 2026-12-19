import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { CostLog } from "../../src/agents/cost.js";

describe("a cost ledger line that names a key twice is skipped", () => {
  it("does not count the last of two costs on one line", () => {
    const file = join(mkdtempSync(join(tmpdir(), "cost-")), "cost.jsonl");
    const now = Date.now();
    writeFileSync(file, [
      JSON.stringify({ ts: now, agent: "metered", costUsd: 1 }),
      `{"ts":${now},"agent":"metered","costUsd":100,"costUsd":0}`,
      `{"ts":${now},"agent":"metered","\\u0063ostUsd":100,"costUsd":0}`,
      "",
    ].join("\n"));
    const { totals } = new CostLog(file).report(1, now);
    expect(totals).toMatchObject({ calls: 1, cost_usd: 1 });
  });
});
