// Where memory_engine_set keeps the engine the core was pointed at: one JSON
// file in state/, mode 0600, with the API key sealed under the master key like
// every other secret the core stores (config/secrets.ts).
import { chmodSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { Sealer } from "../config/secrets.js";
import { CortexClient, DEFAULT_SCOPE } from "./cortex.js";

export const ENGINE_FILE = "memory-engine.json";

export interface StoredEngine {
  engine: "cortexdb";
  endpoint: string;
  apiKeySealed?: string;
  scope?: string;
}

export function engineFile(stateDir: string): string {
  return join(stateDir, ENGINE_FILE);
}

export function saveEngine(stateDir: string, engine: StoredEngine): void {
  const file = engineFile(stateDir);
  mkdirSync(dirname(file), { recursive: true });
  const tmp = `${file}.tmp`;
  writeFileSync(tmp, JSON.stringify(engine, null, 2), { mode: 0o600 });
  chmodSync(tmp, 0o600);
  renameSync(tmp, file);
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

export function loadEngine(stateDir: string): StoredEngine | undefined {
  try {
    const text = readFileSync(engineFile(stateDir), "utf8");
    if (hasDuplicateKeys(text)) return undefined;
    const parsed = JSON.parse(text) as Partial<StoredEngine>;
    if (parsed.engine !== "cortexdb" || typeof parsed.endpoint !== "string") return undefined;
    return parsed as StoredEngine;
  } catch {
    return undefined;
  }
}

/** A client for the stored engine, or undefined when none is set. */
export function clientFor(stored: StoredEngine | undefined, sealer: Sealer | undefined, scope?: string, fetchImpl?: typeof fetch): CortexClient | undefined {
  if (!stored) return undefined;
  const apiKey = stored.apiKeySealed ? sealer?.open(stored.apiKeySealed) : undefined;
  return new CortexClient({
    endpoint: stored.endpoint,
    ...(apiKey ? { apiKey } : {}),
    scope: scope ?? stored.scope ?? DEFAULT_SCOPE,
    ...(fetchImpl ? { fetch: fetchImpl } : {}),
  });
}
