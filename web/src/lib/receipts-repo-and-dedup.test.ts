import { afterEach, describe, expect, it, vi } from 'vitest'
import { assemble, loadReceipts, receiptUrl, resolveDiaryRepo } from './receipts'

const savedDiaryRepo = process.env.DIARY_REPO

afterEach(() => {
  vi.unstubAllGlobals()
  if (savedDiaryRepo === undefined) delete process.env.DIARY_REPO
  else process.env.DIARY_REPO = savedDiaryRepo
})

describe('receipts DIARY_REPO sanitization and assemble seq deduplication', () => {
  it('sanitizes malformed DIARY_REPO values and double-hyphen GitHub owners', async () => {
    expect(receiptUrl('github.create-repo', { repo: 'bad--owner/brain' })).toBeUndefined()
    for (const badEnv of ['', '   ', 'owner/..', 'owner/diary.git', 'evil.com/a/b', 'bad--owner/diary']) {
      process.env.DIARY_REPO = badEnv
      expect(resolveDiaryRepo(), badEnv).toBe('tiny-terminal/diary')
      expect(receiptUrl('giveaway.published', { id: 3 }), badEnv).toBe(
        'https://github.com/tiny-terminal/diary/commits/main/giveaways/drop-3.json',
      )
    }

    process.env.DIARY_REPO = '  tiny-terminal/custom-diary  '
    expect(resolveDiaryRepo()).toBe('tiny-terminal/custom-diary')

    process.env.DIARY_REPO = 'evil.com/../../pwn'
    const fetchSpy = vi.fn(async (_url: string | URL) => new Response('{"seq":0}', { status: 200 }))
    vi.stubGlobal('fetch', fetchSpy)
    const res = await loadReceipts()
    expect(res.url).toBe('https://github.com/tiny-terminal/diary/tree/main/receipts')
    expect(String(fetchSpy.mock.calls[0]?.[0])).toContain('raw.githubusercontent.com/tiny-terminal/diary/main/head.json')
  })

  it('deduplicates repeated seq numbers and orders out-of-order day files descending by seq', () => {
    const dayOlder = [
      '{"seq":1,"at":"2026-11-11T10:00:00Z","kind":"x.post","ref":{}}',
      '{"seq":2,"at":"2026-11-11T11:00:00Z","kind":"x.reply","ref":{}}',
    ].join('\n')
    const dayNewerWithDupe = [
      '{"seq":2,"at":"2026-11-11T11:00:00Z","kind":"x.reply","ref":{}}',
      '{"seq":3,"at":"2026-11-12T09:00:00Z","kind":"x.post","ref":{}}',
    ].join('\n')

    const assembled = assemble(3, [dayOlder, dayNewerWithDupe], 5)
    expect(assembled.latest.map((r) => r.seq)).toEqual([3, 2, 1])
    expect(assembled.tally).toEqual([
      { kind: 'x.post', count: 2 },
      { kind: 'x.reply', count: 1 },
    ])
    expect(assembled.window).toEqual({
      from: '2026-11-11T10:00:00Z',
      count: 3,
      complete: true,
    })
  })
})
