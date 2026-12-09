import { FALLBACK_LANGUAGE, isLanguage, type Language } from "~/i18n/config"
import { getLocale } from "~/i18n/middleware.server"

const DEFAULT_SITE_URL = "http://localhost:8080"

/** What every public page's loader returns: its language and the site's public URL. */
export type PublicPageData = { locale: Language; siteUrl: string }

/**
 * The locale detected for a public page (the default when detection gave an unsupported
 * one) and the public site URL for canonical and hreflang links.
 */
export function publicPageLoader(
  context: Parameters<typeof getLocale>[0]
): PublicPageData {
  const detected = getLocale(context)
  return {
    locale: isLanguage(detected) ? detected : FALLBACK_LANGUAGE,
    siteUrl: process.env.PUBLIC_SITE_URL ?? DEFAULT_SITE_URL,
  }
}
