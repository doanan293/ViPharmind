import type { i18n as I18n, Resource, ResourceLanguage } from "i18next"

import { type Language, NAMESPACES } from "~/i18n/config"

/** One dynamic import per language, so each bundle is its own chunk. */
const BUNDLE_LOADERS: Record<Language, () => Promise<ResourceLanguage>> = {
  vi: async () => (await import("~/i18n/bundles/vi")).default,
  en: async () => (await import("~/i18n/bundles/en")).default,
}

/** The translations of `language` as an i18next `resources` value, fetched on demand. */
export async function loadResources(language: Language): Promise<Resource> {
  return { [language]: await BUNDLE_LOADERS[language]() }
}

/**
 * Makes `language` the active language of a client instance, fetching its translations
 * first when they were not shipped with the page.
 */
export async function switchLanguage(
  i18n: I18n,
  language: Language
): Promise<void> {
  if (!NAMESPACES.every((ns) => i18n.hasResourceBundle(language, ns))) {
    const bundle = await BUNDLE_LOADERS[language]()
    for (const [namespace, strings] of Object.entries(bundle)) {
      i18n.addResourceBundle(language, namespace, strings, true, true)
    }
  }
  await i18n.changeLanguage(language)
}
