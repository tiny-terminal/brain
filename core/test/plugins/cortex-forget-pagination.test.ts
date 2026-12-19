// memory_forget reads every page before it deletes: a page that goes
// nowhere (empty with a cursor, or a cursor that comes back) must end the
// scan as incomplete, not loop forever or count one match twice.
import { describe, expect, it } from "vitest";
import { MemoryTools } from "../../plugins/teeny-cortexdb/tools.js";

function tools(pages: { items: { id: string; text: string }[]; next_cursor: string | null }[]) {
  let calls = 0;
  let forgotten = 0;
  const client = {
    listLearnings: async () => pages[Math.min(calls++, pages.length - 1)],
    forget: async () => {
      forgotten++;
      return 1;
    },
  };
  const made = new MemoryTools({} as never, { get: () => client as never });
  return { made, calls: () => calls, forgotten: () => forgotten };
}

describe("memory_forget over a listing that goes nowhere", () => {
  it("refuses an empty page that still hands back a cursor", async () => {
    const { made, calls, forgotten } = tools([{ items: [], next_cursor: "same" }]);
    const r = await made.run("memory_forget", { query: "harbour", reason: "it was wrong" });
    expect(r.ok).toBe(false);
    expect(r.text).toMatch(/could not be listed whole/);
    expect(calls()).toBe(1);
    expect(forgotten()).toBe(0);
  });

  it("refuses a cursor that comes back, instead of counting a match twice", async () => {
    const page = { items: [{ id: "1", text: "the harbour" }], next_cursor: "again" };
    const { made, forgotten } = tools([page, page]);
    const r = await made.run("memory_forget", { query: "harbour", reason: "it was wrong" });
    expect(r.ok).toBe(false);
    expect(r.text).toMatch(/could not be listed whole/);
    expect(forgotten()).toBe(0);
  });
});
