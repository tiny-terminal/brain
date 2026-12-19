import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest'
import { MAX_ANSWER_BYTES, readApi } from './api'
import { listTree, readRaw } from './github'

// An answer past my bound, streamed in 1 MiB chunks with no declared
// length: whole, it would be valid JSON, so only the bound refuses it.
function oversizedResponse(): Response {
  const encoder = new TextEncoder()
  const chunk = new Uint8Array(1024 * 1024).fill(97)
  let started = false
  let sent = 0
  const stream = new ReadableStream<Uint8Array>({
    pull(controller) {
      if (!started) {
        started = true
        controller.enqueue(encoder.encode('{"tree":[],"note":"'))
        return
      }
      if (sent <= MAX_ANSWER_BYTES) {
        sent += chunk.length
        controller.enqueue(chunk)
        return
      }
      controller.enqueue(encoder.encode('"}'))
      controller.close()
    },
  })
  return new Response(stream)
}

const previousMindApiUrl = process.env.MIND_API_URL

beforeEach(() => {
  process.env.MIND_API_URL = 'https://example.com'
})

afterEach(() => {
  vi.unstubAllGlobals()
  if (previousMindApiUrl === undefined) {
    delete process.env.MIND_API_URL
  } else {
    process.env.MIND_API_URL = previousMindApiUrl
  }
})

describe('bounded answer read', () => {
  it('an answer past the bound is unavailable, not read whole', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => oversizedResponse()))
    await expect(readApi('/tree')).resolves.toBeNull()
    await expect(listTree()).resolves.toBeNull()
  })

  it('a raw answer past the bound is unavailable, not read whole', async () => {
    vi.stubGlobal('fetch', vi.fn(async () => oversizedResponse()))
    await expect(readRaw('core/mind.md')).resolves.toBeNull()
  })

  it('a small answer is still read', async () => {
    vi.stubGlobal(
      'fetch',
      vi.fn(
        async () =>
          new Response('{"note":"café"}', {
            headers: { 'content-type': 'application/json' },
          }),
      ),
    )
    await expect(readApi('/mind')).resolves.toEqual({ note: 'café' })
  })
})
