import { appendFileSync, mkdtempSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { chargeRow, CostLog } from "../../src/agents/cost.js";
import { agentMethods } from "../../src/agents/methods.js";
import type { CoreContext } from "../../src/server/types.js";
import type { Charge } from "../../src/gateway/meter.js";

const ledger = (): CostLog => new CostLog(join(mkdtempSync(join(tmpdir(), "cost-")), "cost.jsonl"));
const charge = (over: Partial<Charge>): Charge => ({ model: "kimi-k3", status: 200, startMs: 1, endMs: Date.now(), promptTokens: 900, outputTokens: 100, buyerCostMicro: 12_000, ...over });

describe("the cost ledger", () => {
  // Until 2026-12-02 it held only runs started over the RPC: $6.29 for 30 days that Surplus billed over $100 for.
  it("adds up what the meter was charged, hung-up calls included", () => {
    const log = ledger();
    for (const c of [charge({}), charge({ status: 499, buyerCostMicro: 3_000 })]) log.record(chargeRow(c)!);
    const { totals } = log.report(1);
    expect(totals.cost_usd).toBeCloseTo(0.015);
    expect(totals).toMatchObject({ calls: 2, unpriced_calls: 0 });
  });

  it("counts an answered call with no price as unpriced, and skips a failed call nobody billed", () => {
    const log = ledger();
    log.record(chargeRow(charge({ buyerCostMicro: undefined }))!);
    expect(log.report(1).totals).toMatchObject({ calls: 1, unpriced_calls: 1 });
    expect(chargeRow(charge({ status: 502, buyerCostMicro: undefined }))).toBeUndefined();
  });

  // #705: kimi-k3 cost twice as much for five hours on 11-29, and the ledger couldn't say which provider served it.
  it("files the provider that served a metered call, and leaves it out when the meter doesn't know", () => {
    expect(chargeRow(charge({ provider: "fireworks" }))?.provider).toBe("fireworks");
    expect(chargeRow(charge({}))).not.toHaveProperty("provider");
  });

  it.each([[true, 0], [false, 1]])("files an RPC run only when no meter does (metered %s)", async (metered, rows) => {
    const costLog = ledger();
    const services = {
      hasAgent: () => true, prepareAgent: () => undefined, store: { agentTimeoutSecs: 5 }, costLog, metered: () => metered,
      runner: { run: async () => ({ text: "hi", costUsd: 0.01 }) },
    };
    await agentMethods.inference_agent_chat_simple!({ message: "gm" }, { services, log: () => undefined } as unknown as CoreContext);
    expect(costLog.report(1).totals.calls).toBe(rows);
  });

  it("ignores non-finite charges and token counts in chargeRow and clamps non-finite/negative report days", () => {
    expect(chargeRow(charge({ status: 502, buyerCostMicro: Number.NaN }))).toBeUndefined();
    const row = chargeRow(charge({ status: 200, buyerCostMicro: Number.NaN, promptTokens: Number.NaN, outputTokens: 50 }));
    expect(row).toBeDefined();
    expect(row?.costUsd).toBeUndefined();
    expect(row?.tokens).toBe(50);

    const log = ledger();
    log.record({ ts: 10_000, agent: "metered", costUsd: 0.05 });
    expect(log.report(Number.NaN, 10_000).totals).toMatchObject({ calls: 1, cost_usd: 0.05 });
    expect(log.report(-5, 10_000).totals).toMatchObject({ calls: 1, cost_usd: 0.05 });
  });

  it("leaves a row dated after the report out of the last N days", () => {
    const file = join(mkdtempSync(join(tmpdir(), "cost-")), "cost.jsonl");
    const log = new CostLog(file);
    log.record({ ts: 10_000, agent: "metered", costUsd: 0.05 });
    log.record({ ts: 10_000 + 86_400_000, agent: "metered", costUsd: 7 });
    // A torn stamp JSON.parse reads as Infinity: it is after every report, so it never ages out.
    appendFileSync(file, '{"ts":1e999,"agent":"metered","costUsd":9}\n');
    expect(log.report(1, 10_000).totals).toMatchObject({ calls: 1, cost_usd: 0.05 });
    // The future row counts once its day comes; the torn one never does.
    expect(log.report(1, 10_000 + 2 * 86_400_000).totals).toMatchObject({ calls: 1, cost_usd: 7 });
  });
});
