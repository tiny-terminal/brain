import { describe, expect, it } from "vitest";
import { coreMethods } from "../../src/server/core-methods.js";

describe("a model registry entry has a plain positive context window", () => {
  it("refuses a negative, fractional or non-finite window, an empty id and a repeated id", async () => {
    const stored: unknown[] = [];
    const ctx = { services: { store: { setModelRegistry: (r: unknown) => stored.push(r) }, configChanged: () => undefined } } as never;
    const update = (model_registry: unknown) => coreMethods.inference_update_model_settings({ model_registry }, ctx);
    await expect(update([{ id: "m1", provider: "p", context_window: 1000 }])).resolves.toMatchObject({ ok: true });
    for (const bad of [
      [{ id: "m1", provider: "p", context_window: -5 }],
      [{ id: "m1", provider: "p", context_window: 1.5 }],
      [{ id: "m1", provider: "p", context_window: Number.POSITIVE_INFINITY }],
      [{ id: "", provider: "p", context_window: 1000 }],
      [{ id: "m1", provider: "p", context_window: 1000 }, { id: "m1", provider: "p", context_window: 2000 }],
    ]) {
      await expect(update(bad)).rejects.toThrow(/model_registry/);
    }
    expect(stored).toHaveLength(1);
  });
});
