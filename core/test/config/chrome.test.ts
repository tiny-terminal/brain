import { chmodSync, mkdirSync, mkdtempSync, symlinkSync, writeFileSync } from "node:fs";
import { tmpdir } from "node:os";
import { delimiter, join } from "node:path";
import { describe, expect, it } from "vitest";
import { findChrome } from "../../src/config/chrome.js";

const scratch = (): string => mkdtempSync(join(tmpdir(), "chrome-"));

function binary(dir: string, name = "chromium"): string {
  const file = join(dir, name);
  writeFileSync(file, "#!/bin/sh\n");
  chmodSync(file, 0o755);
  return file;
}

describe("finding the Chrome binary", () => {
  it("I take an executable file from $CHROME_BIN, and a link to one", () => {
    const dir = scratch();
    const file = binary(dir, "chrome");
    expect(findChrome({ CHROME_BIN: file })).toBe(file);
    const link = join(dir, "browser");
    symlinkSync(file, link);
    expect(findChrome({ CHROME_BIN: link })).toBe(link);
  });

  it("I do not take a directory as the binary, however searchable it is", () => {
    const dir = scratch();
    // The install directory is the easy $CHROME_BIN to write by mistake:
    // it is X_OK (searchable), so an access check alone hands it over as
    // the browser to launch.
    expect(findChrome({ CHROME_BIN: dir })).toBeUndefined();
    const plain = join(dir, "chrome");
    writeFileSync(plain, "not a program\n");
    chmodSync(plain, 0o644);
    expect(findChrome({ CHROME_BIN: plain })).toBeUndefined();
  });

  it("I walk past a directory named like the browser on PATH to the real one", () => {
    const first = scratch();
    mkdirSync(join(first, "chromium"));
    const second = scratch();
    const file = binary(second);
    expect(findChrome({ PATH: [first, second].join(delimiter) })).toBe(file);
    expect(findChrome({ PATH: first })).toBeUndefined();
  });
});
