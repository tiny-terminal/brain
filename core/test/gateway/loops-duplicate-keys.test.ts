import { mkdtempSync, rmSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { join } from "node:path";
import { describe, expect, it } from "vitest";
import { abortStatus, LoopAborter } from "../../src/gateway/loops.js";

describe("a loop record that names a key twice aborts nothing", () => {
  it("reads an ordinary answer, and a repeated status proves nothing", () => {
    expect(abortStatus({ stdout: '{"status":"aborted"}', stderr: "", code: 0 })).toBe("aborted");
    expect(abortStatus({ stdout: '{"status":"error","status":"aborted"}', stderr: "", code: 0 })).toBe("unknown");
    expect(abortStatus({ stdout: '{"\\u0073tatus":"error","status":"aborted"}', stderr: "", code: 0 })).toBe("unknown");
  });

  it("skips a record naming its run twice, and aborts an ordinary one", async () => {
    const dir = mkdtempSync(join(tmpdir(), "loops-dup-"));
    try {
      const file = join(dir, "loops.jsonl");
      const calls: string[] = [];
      const aborter = new LoopAborter({
        file, env: () => ({}), command: { cmd: "openclaw", args: [] }, log: () => undefined,
        exec: async (_cmd, args) => { calls.push(args.join(" ")); return { stdout: '{"status":"aborted"}', stderr: "", code: 0 }; },
      });
      writeFileSync(file, '{"runId":"looping","runId":"other","sessionKey":"s"}\n');
      await aborter.check();
      expect(calls).toEqual([]);
      writeFileSync(file, '{"runId":"looping","sessionKey":"s"}\n');
      await aborter.check();
      expect(calls.length).toBeGreaterThan(0);
      expect(calls[0]).toContain("looping");
    } finally { rmSync(dir, { recursive: true, force: true }); }
  });
});
