import type { MetadataRoute } from "next"

// Rendered once at build time: the site is a static export.
export const dynamic = "force-static"

const DEFAULT_SITE_URL = "https://tinyterminal.wiki"

/**
 * The site's own address for the sitemap. A blank or malformed
 * NEXT_PUBLIC_SITE_URL (an empty value in a deploy env, say) is not an
 * address a crawler can follow, and neither is one carrying credentials,
 * a query or a fragment: those fall back to the published address
 * instead of being printed as the site's one page.
 */
function siteUrl(): string {
  const raw = process.env.NEXT_PUBLIC_SITE_URL?.trim()
  if (!raw) return DEFAULT_SITE_URL
  try {
    const parsed = new URL(raw)
    if (
      (parsed.protocol !== "https:" && parsed.protocol !== "http:") ||
      parsed.username ||
      parsed.password ||
      parsed.search ||
      parsed.hash
    ) {
      return DEFAULT_SITE_URL
    }
    return `${parsed.origin}${parsed.pathname.replace(/\/+$/, "")}`
  } catch {
    return DEFAULT_SITE_URL
  }
}

/** The one page. It changes as often as tiny terminal does. */
export default function sitemap(): MetadataRoute.Sitemap {
  return [
    { url: siteUrl(), changeFrequency: "daily", priority: 1 },
  ]
}
