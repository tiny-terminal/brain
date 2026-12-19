import { describe, expect, it } from "vitest";
import { runView, view } from "../../src/cron/map.js";

describe("a Gateway timestamp that names no instant", () => {
  it("is left out of a job's view, not a RangeError that takes the whole list down", () => {
    const job = view({
      id: "j",
      createdAtMs: Number.POSITIVE_INFINITY,
      state: { nextRunAtMs: Number.POSITIVE_INFINITY, lastRunAtMs: 9007199254740991, runningAtMs: Number.NaN },
    });
    expect(job).not.toHaveProperty("next_run");
    expect(job).not.toHaveProperty("last_run");
    expect(job).not.toHaveProperty("created_ms");
    expect(job).not.toHaveProperty("next_run_ms");
    expect(job).not.toHaveProperty("last_run_ms");
    expect(job).not.toHaveProperty("running_ms");
  });

  it("is left out of a run's view, and a torn duration makes no finish", () => {
    expect(runView({ jobId: "j", runAtMs: 1000, durationMs: Number.POSITIVE_INFINITY, status: "ok" })).toEqual({
      job_id: "j",
      status: "ok",
      started_ms: 1000,
      seq: 1000,
      output: "",
    });
  });
});
