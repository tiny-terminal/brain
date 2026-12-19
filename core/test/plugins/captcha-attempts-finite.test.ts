import { describe, expect, it } from "vitest";
import { Jev, type Post } from "../../plugins/teeny-captcha/jev.js";
import { solveCaptcha, type CaptchaPage, type Scan, type Widget } from "../../plugins/teeny-captcha/solve.js";

const VIEW = { width: 1280, height: 800 };
const challenge: Widget = { vendor: "recaptcha", role: "challenge", visible: true, answered: false, rect: { x: 100, y: 100, width: 400, height: 580 } };

function scripted(): CaptchaPage & { presses: [number, number][] } {
  const presses: [number, number][] = [];
  const scan: Scan = { widgets: [challenge], solved: false, viewport: VIEW };
  return {
    presses,
    scan: async () => scan,
    shoot: async (rect) => ({ rect, png: "cG5n" }),
    press: async (x, y) => { presses.push([x, y]); return true; },
    pause: async () => undefined,
  };
}
function fakeJev(): Post {
  return (async (_url: string, init: { body: string }) => {
    const body = JSON.parse(init.body) as { questions: Record<string, { type: string }> };
    const answers = Object.fromEntries(Object.entries(body.questions).map(([id, q]) => [id,
      id === "layout" ? { type: "choice", choice: "grid_3x3" }
      : q.type === "box" ? { type: "box", box: { left: 0, right: 1, top: 0.1, bottom: 0.85 }, confidence: 0.9 }
      : { type: "noul", noul: 0 }]));
    return { ok: true, status: 200, json: async () => ({ answers }) };
  }) as unknown as Post;
}

describe("a captcha attempt count read plainly", () => {
  it("ends after the default attempts when the count is NaN, not never", async () => {
    const page = scripted();
    const out = await solveCaptcha(page, new Jev({ provider: "type_safe", model: "m", key: "k", post: fakeJev() }), Number.NaN);
    expect(out.outcome).toBe("unsolved");
    expect(out.attempts).toBe(3);
  });
  it("caps an infinite count at the ceiling", async () => {
    const page = scripted();
    const out = await solveCaptcha(page, new Jev({ provider: "type_safe", model: "m", key: "k", post: fakeJev() }), Number.POSITIVE_INFINITY);
    expect(out.outcome).toBe("unsolved");
    expect(out.attempts).toBe(10);
  });
});
