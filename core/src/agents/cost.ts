// A ledger of model calls, so cost_report can answer `{totals}` for the last N
// days. With the model meter on (gateway/meter.ts) it is one JSON line per
// model call, whoever made it: the mind's and the babysitter's cron runs never
// pass through the core's RPC, so a line per RPC run (what it was until
// 2026-12-02, and still is without the meter) left most of the bill out.
import { appendFileSync, existsSync, mkdirSync, readFileSync } from "node:fs";
import { dirname } from "node:path";
import type { Charge } from "../gateway/meter.js";

export interface CostRow {
  ts: number;
  agent: string;
  model?: string;
  /** The Surplus provider family that served a metered call (x-si-provider-family), so a price jump can be traced to a route. */
  provider?: string;
  costUsd?: number;
  tokens?: number;
}

/** The agent a metered row is filed under: the meter sees a call, not which agent made it. */
export const METERED = "metered";

/** A metered call's ledger row, or undefined for a call that failed and was not billed. */
export function chargeRow(c: Charge): CostRow | undefined {
  const buyerCostMicro = typeof c.buyerCostMicro === "number" && Number.isFinite(c.buyerCostMicro) ? c.buyerCostMicro : undefined;
  if (buyerCostMicro === undefined && c.status !== 200) return undefined;
  const promptTokens = typeof c.promptTokens === "number" && Number.isFinite(c.promptTokens) ? c.promptTokens : 0;
  const outputTokens = typeof c.outputTokens === "number" && Number.isFinite(c.outputTokens) ? c.outputTokens : 0;
  const tokens = promptTokens + outputTokens;
  return {
    ts: c.endMs,
    agent: METERED,
    ...(c.model ? { model: c.model } : {}),
    ...(c.provider ? { provider: c.provider } : {}),
    ...(buyerCostMicro !== undefined ? { costUsd: buyerCostMicro / 1e6 } : {}),
    ...(tokens > 0 ? { tokens } : {}),
  };
}

/** True when any object in TEXT names a key twice (an escaped spelling counts). JSON.parse alone keeps the last value, so an answer that names a field twice is ambiguous about which value was meant. */
function hasDuplicateKeys(text: string): boolean {
  const stack: Array<Set<string> | null> = [];
  let i = 0;
  while (i < text.length) {
    const ch = text[i] as string;
    if (ch === '"') {
      let j = i + 1;
      while (j < text.length && text[j] !== '"') j += text[j] === "\\" ? 2 : 1;
      const token = text.slice(i, j + 1);
      let k = j + 1;
      while (k < text.length && /\s/.test(text[k] as string)) k += 1;
      const top = stack[stack.length - 1];
      if (top && text[k] === ":") {
        let key: string;
        try { key = JSON.parse(token) as string; } catch { return true; }
        if (top.has(key)) return true;
        top.add(key);
      }
      i = j + 1;
    } else if (ch === "{") { stack.push(new Set()); i += 1; }
    else if (ch === "[") { stack.push(null); i += 1; }
    else if (ch === "}" || ch === "]") { stack.pop(); i += 1; }
    else i += 1;
  }
  return false;
}

export class CostLog {
  constructor(private readonly file: string) {}

  record(row: CostRow): void {
    mkdirSync(dirname(this.file), { recursive: true });
    appendFileSync(this.file, `${JSON.stringify(row)}\n`, { mode: 0o600 });
  }

  rows(sinceMs: number): CostRow[] {
    if (!existsSync(this.file)) return [];
    const out: CostRow[] = [];
    for (const line of readFileSync(this.file, "utf8").split("\n")) {
      if (!line.trim()) continue;
      if (hasDuplicateKeys(line)) continue;
      try {
        const row = JSON.parse(line) as CostRow;
        if (typeof row.ts === "number" && row.ts >= sinceMs) out.push(row);
      } catch {
        // a torn line is skipped, never fatal
      }
    }
    return out;
  }

  report(days: number, now: number = Date.now()): { totals: Record<string, number>; days: number } {
    const safeDays = Number.isFinite(days) && days > 0 ? days : 0;
    const rows = this.rows(now - safeDays * 86_400_000);
    let cost = 0;
    let unpriced = 0;
    for (const r of rows) {
      if (typeof r.costUsd === "number" && Number.isFinite(r.costUsd)) cost += r.costUsd;
      else unpriced += 1;
    }
    // A metered row is what Surplus charged. An unmetered run's costUsd is OpenClaw's (recorded, else estimated
    // from the model's price): it is all counted as charged; there is no separate estimated figure.
    return { days: safeDays, totals: { cost_usd: cost, calls: rows.length, unpriced_calls: unpriced, charged_usd: cost, estimated_usd: 0 } };
  }
}
