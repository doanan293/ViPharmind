import type { InitOptions } from "i18next"

/** UI languages, Vietnamese first; every namespace has a resource file for each. */
export const SUPPORTED_LANGUAGES = ["vi", "en"] as const
/** One of `SUPPORTED_LANGUAGES`; narrow unknown input with `isLanguage`. */
export type Language = (typeof SUPPORTED_LANGUAGES)[number]
/** The default language: used when nothing else picks one, and the unprefixed public URLs. */
export const FALLBACK_LANGUAGE: Language = "vi"

/** The i18next namespaces, one JSON file per language each under `resources/`. */
export const NAMESPACES = [
  "common",
  "auth",
  "chat",
  "citations",
  "settings",
  "landing",
  "errors",
  "audit",
  "organizations",
  "collections",
  "admin",
] as const

/**
 * The i18next init options shared by the server, the client and tests; set `lng` and
 * `resources` per use (the server and tests take `resources` from `resources.ts`, the client
 * loads one language through `load-language.ts`).
 */
export const i18nextOptions = {
  fallbackLng: FALLBACK_LANGUAGE,
  supportedLngs: SUPPORTED_LANGUAGES,
  ns: [...NAMESPACES],
  defaultNS: "common",
  interpolation: { escapeValue: false },
} satisfies InitOptions

/** Type guard for values from cookies, URLs or headers that should be a `Language`. */
export function isLanguage(value: unknown): value is Language {
  return SUPPORTED_LANGUAGES.some((language) => language === value)
}

/** Only public pages carry a language prefix, and only for non-default languages. */
export function localeFromPath(pathname: string): Language | null {
  const firstSegment = pathname.split("/")[1]
  return (
    SUPPORTED_LANGUAGES.find(
      (language) => language !== FALLBACK_LANGUAGE && language === firstSegment
    ) ?? null
  )
}

/** Public pages besides the landing page; each also exists under `/en`. */
const PUBLIC_PAGE_PATHS = ["/privacy", "/terms"] as const

/** Public pages get their language from the URL so SSR, prerendered files and hreflang agree. */
export function publicPageLocale(pathname: string): Language | null {
  if (pathname === "/" || PUBLIC_PAGE_PATHS.some((path) => path === pathname)) {
    return FALLBACK_LANGUAGE
  }
  return localeFromPath(pathname)
}

/**
 * The page path behind a React Router single-fetch data request.
 *
 * Middleware sees the raw request URL (`/_.data`, `/en.data`, `/en/_.data`); React Router
 * normalizes it internally with the same two rules but does not export that helper.
 */
export function documentPathname(pathname: string): string {
  if (pathname.endsWith("/_.data")) {
    return pathname.slice(0, -"_.data".length)
  }
  return pathname.endsWith(".data")
    ? pathname.slice(0, -".data".length)
    : pathname
}
