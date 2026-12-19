import { describe, expect, it } from "vitest";
import { pickTab, tabList } from "../../plugins/teeny-guardrails/browser.js";

describe("a tab list that names a key twice is unreadable", () => {
  it("picks the named tab from an ordinary list and refuses a repeated url or target", () => {
    expect(pickTab(tabList('[{"url":"https://example.org/","targetId":"t1"}]'), "t1")).toBe("https://example.org/");
    expect(() => tabList('[{"url":"https://example.org/","url":"https://other.example/","targetId":"t1"}]')).toThrow(/unreadable tab list/);
    expect(() => tabList('[{"url":"https://example.org/","targetId":"t1","\\u0074argetId":"t2"}]')).toThrow(/unreadable tab list/);
  });
});
