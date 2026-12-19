import { afterEach, describe, expect, it, vi } from "vitest"

async function sitemapWith(value: string | undefined) {
  vi.resetModules()
  if (value === undefined) delete process.env.NEXT_PUBLIC_SITE_URL
  else process.env.NEXT_PUBLIC_SITE_URL = value
  const { default: sitemap } = await import("./sitemap")
  return sitemap()
}

afterEach(() => {
  delete process.env.NEXT_PUBLIC_SITE_URL
  vi.resetModules()
})

describe("sitemap", () => {
  it("names the published address by default and a configured one as given", async () => {
    expect((await sitemapWith(undefined))[0]?.url).toBe("https://tinyterminal.wiki")
    expect((await sitemapWith("https://example.com/"))[0]?.url).toBe("https://example.com")
  })

  it("falls back rather than print a blank or malformed site address", async () => {
    for (const value of ["", "   ", "not a url", "javascript:alert(1)", "https://user:pass@example.com", "https://example.com/?x=1"]) {
      expect((await sitemapWith(value))[0]?.url).toBe("https://tinyterminal.wiki")
    }
  })
})
