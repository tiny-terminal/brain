import { afterEach, describe, expect, it, vi } from 'vitest'
import { apiUrl, readApi } from './api'

describe('an API answer that names a key twice is unavailable', () => {
  afterEach(() => {
    vi.unstubAllGlobals()
    delete process.env.MIND_API_URL
    delete process.env.MIND_FEED_URL
  })

  it('reads a clean answer and refuses a duplicated field', async () => {
    process.env.MIND_API_URL = 'https://example.test'
    const answering = (text: string) =>
      vi.stubGlobal('fetch', async () => new Response(text, { headers: { 'content-type': 'application/json' } }))
    answering('{"count":3}')
    await expect(readApi('/mind')).resolves.toEqual({ count: 3 })
    answering('{"count":3,"count":99}')
    await expect(readApi('/mind')).resolves.toBeUndefined()
  })
})

describe('a malformed mind API base does not hide the older feed setting', () => {
  afterEach(() => {
    delete process.env.MIND_API_URL
    delete process.env.MIND_FEED_URL
  })

  it('falls back to MIND_FEED_URL when MIND_API_URL is not a usable base', () => {
    process.env.MIND_API_URL = 'not a url'
    process.env.MIND_FEED_URL = 'https://example.test/mind'
    expect(apiUrl('/mind')).toBe('https://example.test/mind')
    process.env.MIND_API_URL = 'https://api.example.test'
    expect(apiUrl('/mind')).toBe('https://api.example.test/mind')
  })
})
