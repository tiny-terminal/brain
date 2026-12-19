// The HTTP side: GET /health and POST /rpc (JSON-RPC 2.0, bearer token). The
// transport is the one core/test/contract/_rpc_envelope.json records and
// bin/oh speaks: a request {jsonrpc, id, method: "openhuman.<m>", params};
// an answer {jsonrpc, id, result} or {jsonrpc, id, error: {code, message}}.
import { timingSafeEqual } from "node:crypto";
import { createServer, type IncomingMessage, type Server, type ServerResponse } from "node:http";
import type { RpcHandler, CoreContext } from "./types.js";
import { RpcError } from "./types.js";

const MAX_BODY = 16 * 1024 * 1024;
const PREFIX = "openhuman.";

export interface HttpOptions {
  registry: ReadonlyMap<string, RpcHandler>;
  token: string;
  ctx: CoreContext;
}

function sameToken(given: string, expected: string): boolean {
  const a = Buffer.from(given);
  const b = Buffer.from(expected);
  return a.length === b.length && timingSafeEqual(a, b);
}

function send(res: ServerResponse, status: number, body: unknown): void {
  const text = JSON.stringify(body);
  res.writeHead(status, { "content-type": "application/json", "content-length": Buffer.byteLength(text) });
  res.end(text);
}

function readBody(req: IncomingMessage): Promise<string> {
  return new Promise((resolve, reject) => {
    const chunks: Buffer[] = [];
    let size = 0;
    let over = false;
    req.on("data", (c: Buffer) => {
      if (over) return; // the rest is read and dropped, never kept
      size += c.length;
      if (size > MAX_BODY) {
        over = true;
        chunks.length = 0;
        // The socket stays up so the 413 can be sent; the caller closes it after the answer.
        reject(new RpcError("request body too large", -32600));
        return;
      }
      chunks.push(c);
    });
    req.on("end", () => resolve(Buffer.concat(chunks).toString("utf8")));
    req.on("error", reject);
  });
}

const rpcError = (id: unknown, code: number, message: string, data?: unknown) => ({
  jsonrpc: "2.0",
  id: id ?? null,
  error: { code, message, ...(data !== undefined ? { data } : {}) },
});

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

export async function handleRpc(opts: HttpOptions, raw: string): Promise<unknown> {
  let req: unknown;
  try {
    if (hasDuplicateKeys(raw)) throw new Error("duplicate keys");
    req = JSON.parse(raw);
  } catch {
    return rpcError(null, -32700, "parse error");
  }
  if (typeof req !== "object" || req === null || Array.isArray(req)) return rpcError(null, -32600, "invalid request");
  const { id, method, params, jsonrpc } = req as { id?: unknown; method?: unknown; params?: unknown; jsonrpc?: unknown };
  // Checked before any handler runs: a "1.0" request must not change state, and an object id is not echoed back.
  if (jsonrpc !== "2.0") return rpcError(null, -32600, 'invalid request: jsonrpc must be "2.0"');
  if (id !== undefined && id !== null && typeof id !== "string" && typeof id !== "number") {
    return rpcError(null, -32600, "invalid request: id must be a string, a number or null");
  }
  if (typeof method !== "string") return rpcError(id, -32600, "invalid request: method must be a string");
  const name = method.startsWith(PREFIX) ? method.slice(PREFIX.length) : method;
  const handler = opts.registry.get(name);
  if (!handler) return rpcError(id, -32601, `method not found: ${method}`);
  if (params !== undefined && (typeof params !== "object" || params === null || Array.isArray(params))) {
    return rpcError(id, -32602, "params must be an object");
  }
  const started = Date.now();
  try {
    const result = await handler((params ?? {}) as Record<string, unknown>, opts.ctx);
    opts.ctx.log("info", "rpc", { method: name, ms: Date.now() - started });
    return { jsonrpc: "2.0", id: id ?? null, result: result === undefined ? null : result };
  } catch (e) {
    // The message is quoted by callers (they match WALLET_POLICY_REFUSED: and similar); params are never logged.
    const code = e instanceof RpcError ? e.code : -32000;
    const message = e instanceof Error ? e.message : String(e);
    opts.ctx.log("warn", "rpc failed", { method: name, ms: Date.now() - started, code });
    return rpcError(id, code, message, e instanceof RpcError ? e.data : undefined);
  }
}

export function createHttpServer(opts: HttpOptions): Server {
  const server = createServer((req, res) => {
    void (async () => {
      const url = (req.url ?? "").split("?")[0];
      if (req.method === "GET" && url === "/health") return send(res, 200, { ok: true });
      if (url !== "/rpc") return send(res, 404, { error: "not found" });
      if (req.method !== "POST") return send(res, 405, { error: "method not allowed" });
      const auth = req.headers.authorization ?? "";
      const given = auth.startsWith("Bearer ") ? auth.slice(7).trim() : "";
      if (!given || !sameToken(given, opts.token)) return send(res, 401, { error: "unauthorized" });
      let body: string;
      try {
        body = await readBody(req);
      } catch (e) {
        res.setHeader("connection", "close");
        return send(res, 413, rpcError(null, -32600, e instanceof Error ? e.message : "bad body"));
      }
      send(res, 200, await handleRpc(opts, body));
    })().catch((e: unknown) => {
      opts.ctx.log("error", "http handler crashed", { error: String(e) });
      if (!res.headersSent) send(res, 500, { error: "internal error" });
    });
  });
  // An agent turn lasts minutes: no request or socket timeout of ours.
  server.requestTimeout = 0;
  server.timeout = 0;
  server.headersTimeout = 60_000;
  return server;
}
