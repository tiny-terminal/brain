// The core's own settings, the ones bin/spine sets over RPC at every boot:
// the agent turn budget, the model and the endpoint key, the model registry,
// and provider credentials. One JSON file in state/, mode 0600; keys and
// tokens are stored sealed (config/secrets.ts), never in clear.
import { chmodSync, mkdirSync, readFileSync, renameSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import type { Sealer } from "./secrets.js";

/** OpenHuman's own default: a cron agent turn stopped at 120 s until bin/spine raised it. */
export const DEFAULT_AGENT_TIMEOUT_SECS = 120;

export interface ModelRegistryEntry {
  id: string;
  provider: string;
  context_window: number;
  [key: string]: unknown;
}

export interface StoredSettings {
  agentTimeoutSecs: number;
  localAi: { runtimeEnabled: boolean; optInConfirmed: boolean; nativeToolCalling: boolean; apiKeySealed?: string };
  models: Record<string, string>;
  modelRegistry: ModelRegistryEntry[];
  credentials: Record<string, { tokenSealed: string; active: boolean }>;
}

const EMPTY: StoredSettings = {
  agentTimeoutSecs: DEFAULT_AGENT_TIMEOUT_SECS,
  localAi: { runtimeEnabled: false, optInConfirmed: false, nativeToolCalling: true },
  models: {},
  modelRegistry: [],
  credentials: {},
};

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

export class SettingsStore {
  private data: StoredSettings;
  private readonly file: string;

  constructor(stateDir: string, private readonly sealer: Sealer | undefined) {
    this.file = join(stateDir, "core-settings.json");
    this.data = this.read();
  }

  private read(): StoredSettings {
    try {
      const text = readFileSync(this.file, "utf8");
      if (hasDuplicateKeys(text)) throw new Error("core-settings.json names a key twice");
      const parsed = JSON.parse(text) as Partial<StoredSettings>;
      return {
        ...structuredClone(EMPTY),
        ...parsed,
        localAi: { ...EMPTY.localAi, ...parsed.localAi },
      };
    } catch {
      return structuredClone(EMPTY);
    }
  }

  private save(): void {
    mkdirSync(dirname(this.file), { recursive: true });
    const tmp = `${this.file}.tmp`;
    writeFileSync(tmp, JSON.stringify(this.data, null, 2), { mode: 0o600 });
    chmodSync(tmp, 0o600);
    renameSync(tmp, this.file);
  }

  private need(): Sealer {
    if (!this.sealer) throw new Error("no master key: cannot store or read a secret");
    return this.sealer;
  }

  get snapshot(): Readonly<StoredSettings> {
    return this.data;
  }

  get agentTimeoutSecs(): number {
    return this.data.agentTimeoutSecs;
  }

  setAgentTimeout(secs: number): void {
    this.data.agentTimeoutSecs = secs;
    this.save();
  }

  setLocalAi(update: {
    runtimeEnabled: boolean;
    optInConfirmed: boolean;
    nativeToolCalling: boolean;
    apiKey?: string;
  }): void {
    const sealed = update.apiKey ? this.need().seal(update.apiKey) : this.data.localAi.apiKeySealed;
    this.data.localAi = {
      runtimeEnabled: update.runtimeEnabled,
      optInConfirmed: update.optInConfirmed,
      nativeToolCalling: update.nativeToolCalling,
      ...(sealed ? { apiKeySealed: sealed } : {}),
    };
    this.save();
  }

  /** The endpoint key in clear, for the Gateway's environment only. */
  localAiApiKey(): string | undefined {
    const sealed = this.data.localAi.apiKeySealed;
    return sealed ? this.need().open(sealed) : undefined;
  }

  setModels(models: Record<string, string>): void {
    this.data.models = { ...models };
    this.save();
  }

  setModelRegistry(registry: ModelRegistryEntry[]): void {
    this.data.modelRegistry = registry.map((e) => ({ ...e }));
    this.save();
  }

  storeCredential(provider: string, token: string, active: boolean): void {
    this.data.credentials[provider] = { tokenSealed: this.need().seal(token), active };
    this.save();
  }

  credential(provider: string): string | undefined {
    const c = this.data.credentials[provider];
    return c ? this.need().open(c.tokenSealed) : undefined;
  }
}
