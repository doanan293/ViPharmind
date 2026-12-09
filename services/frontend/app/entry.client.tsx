import { createInstance } from "i18next"
import { StrictMode, startTransition } from "react"
import { hydrateRoot } from "react-dom/client"
import { I18nextProvider, initReactI18next } from "react-i18next"
import { HydratedRouter } from "react-router/dom"

import { FALLBACK_LANGUAGE, i18nextOptions, isLanguage } from "~/i18n/config"
import { loadResources } from "~/i18n/load-language"
import { applyZodLocale } from "~/i18n/zod-locale"

async function hydrate() {
  // One explicit instance, handed to the provider, like the server side does per request.
  const i18n = createInstance()
  const lang = document.documentElement.lang
  const language = isLanguage(lang) ? lang : FALLBACK_LANGUAGE
  await i18n.use(initReactI18next).init({
    ...i18nextOptions,
    // Only the page's own language ships with it; the other loads when the user switches.
    resources: await loadResources(language),
    lng: language,
  })
  applyZodLocale(i18n.language)
  i18n.on("languageChanged", applyZodLocale)

  startTransition(() => {
    hydrateRoot(
      document,
      <I18nextProvider i18n={i18n}>
        <StrictMode>
          <HydratedRouter />
        </StrictMode>
      </I18nextProvider>
    )
  })
}

hydrate().catch((error: unknown) => {
  console.error(error)
})
