// How the core reaches the openclaw package: one place that knows the binary.
import { existsSync, readFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { fileURLToPath } from "node:url";

/** The installed package's directory: openclaw's `exports` hide package.json, so look for it in node_modules going up. */
function packageDir(): string {
  let dir = dirname(fileURLToPath(import.meta.url));
  for (;;) {
    const candidate = join(dir, "node_modules", "openclaw");
    if (existsSync(join(candidate, "openclaw.mjs"))) return candidate;
    const parent = dirname(dir);
    if (parent === dir) throw new Error("the openclaw package is not installed");
    dir = parent;
  }
}

/** The command and leading args that run `openclaw`; OPENCLAW_BIN overrides (tests, a global install). */
export function openclawCommand(env: Readonly<Record<string, string | undefined>> = process.env): { cmd: string; args: string[] } {
  if (env.OPENCLAW_BIN) return { cmd: env.OPENCLAW_BIN, args: [] };
  return { cmd: process.execPath, args: [join(packageDir(), "openclaw.mjs")] };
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

/** The version a package.json text names, or undefined when it names none — or names a key twice. */
export function packageVersion(text: string): string | undefined {
  if (hasDuplicateKeys(text)) return undefined;
  let pkg: { version?: unknown };
  try {
    pkg = JSON.parse(text) as { version?: unknown };
  } catch {
    return undefined;
  }
  return typeof pkg.version === "string" && pkg.version ? pkg.version : undefined;
}

/** The pinned openclaw's version (its package.json), which an official plugin installed beside it must match. */
export function openclawVersion(): string {
  const version = packageVersion(readFileSync(join(packageDir(), "package.json"), "utf8"));
  if (!version) throw new Error("the openclaw package has no version");
  return version;
}
