import { mkdtempSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { Ledger, utcDay, type LanesConfig } from "../../plugins/teeny-lanes/lanes.js";

describe("a usage row that names a field twice, or a total that is not finite, counts for nothing", () => {
  it("rebuilds totals from ordinary rows only", () => {
    const dir = mkdtempSync(join(tmpdir(), "lanes-dup-"));
    const ts = Date.UTC(2026, 11, 14, 1, 0, 0);
    const rows = [
      '{"lane":"free","session":"s1","total":10}',
      '{"lane":"free","session":"s1","total":1000,"total":1}',
      '{"lane":"free","session":"s1","total":1e999}',
      '{"lane":"free","session":"s1","total":-50}',
    ];
    writeFileSync(join(dir, `usage-${utcDay(ts)}.jsonl`), rows.join("\n") + "\n");
    const cfg: LanesConfig = { provider: "p", ledgerDir: dir, lanes: [{ id: "free", match: ["agent:*"], dailyTokens: 100 }] };
    const row = new Ledger(cfg).record({ ts, session: "agent:x", total: 5 });
    expect(row.laneDay).toBe(15);
  });
});
