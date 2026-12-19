// X's webhook on Teeny's own Cloudflare account: the Worker `teeny-xhook`
// on workers.dev, which hands each delivery to xhook through the Cloudflare
// Tunnel (deploy/cloudflared/config.yml) by a Workers VPC binding. No domain:
// the Worker's workers.dev address is the public name, and the tunnel has
// none of its own.
//
// It forwards X's webhook path and nothing else. The VPC service (`XHOOK`)
// is fixed to xhook's address on the `edge` network and port 3110, so the
// URL fetched below only sets the Host header; the path is the one xhook
// answers (hands/lib/teeny_hands/x/webhook.py, PATHS). The body goes through
// byte for byte, because xhook checks X's signature over exactly those bytes.
//
// deploy/cloudflared/deploy.sh uploads it.

const PATH = "/api/webhooks/x"

// The most of a delivery I read: xhook's own cap (MAX_BODY in
// hands/lib/teeny_hands/x/webhook.py), which refuses a longer body with a
// 413. Reading the whole body first, as arrayBuffer() does, would let a
// delivery far past that cap fill this Worker's memory before xhook ever
// got to refuse it, so I stop at the cap here and refuse it the same way.
const MAX_BODY = 1024 * 1024

// The request body byte for byte, or null when it runs past MAX_BODY.
async function readBody(request) {
  if (request.body === null) return new ArrayBuffer(0)
  const reader = request.body.getReader()
  const chunks = []
  let total = 0
  for (;;) {
    const { done, value } = await reader.read()
    if (done) break
    total += value.byteLength
    if (total > MAX_BODY) {
      try {
        await reader.cancel()
      } catch {
        // A reader that will not cancel cleanly does not change my answer:
        // the delivery is already past my cap, so I still refuse it.
      }
      return null
    }
    chunks.push(value)
  }
  const body = new Uint8Array(total)
  let at = 0
  for (const chunk of chunks) {
    body.set(chunk, at)
    at += chunk.byteLength
  }
  return body.buffer
}

export default {
  async fetch(request, env) {
    const url = new URL(request.url)
    if (url.pathname !== PATH) return new Response("not found\n", { status: 404 })
    if (request.method !== "GET" && request.method !== "POST") {
      return new Response("method not allowed\n", { status: 405, headers: { allow: "GET, POST" } })
    }
    const headers = new Headers()
    for (const name of ["content-type", "x-twitter-webhooks-signature", "user-agent"]) {
      const value = request.headers.get(name)
      if (value !== null) headers.set(name, value)
    }
    const body = request.method === "POST" ? await readBody(request) : undefined
    if (body === null) return new Response("too large\n", { status: 413 })
    try {
      return await env.XHOOK.fetch(`http://xhook${PATH}${url.search}`, { method: request.method, headers, body })
    } catch {
      // The tunnel or xhook is down: X retries what it does not see acknowledged.
      return new Response("unavailable\n", { status: 503 })
    }
  },
}
