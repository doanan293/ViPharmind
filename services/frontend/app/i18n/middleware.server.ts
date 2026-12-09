import { initReactI18next } from "react-i18next"
import { createI18nextMiddleware } from "remix-i18next"

import {
  documentPathname,
  FALLBACK_LANGUAGE,
  i18nextOptions,
  publicPageLocale,
  SUPPORTED_LANGUAGES,
} from "~/i18n/config"
import { localeCookie } from "~/i18n/locale.server"
import { resources } from "~/i18n/resources"

export const [i18nextMiddleware, getLocale, getInstance] =
  createI18nextMiddleware({
    detection: {
      supportedLanguages: [...SUPPORTED_LANGUAGES],
      fallbackLanguage: FALLBACK_LANGUAGE,
      cookie: localeCookie,
      order: ["custom", "cookie", "header"],
      // Data requests (`/en.data`) must resolve to the language of the page they load.
      findLocale: ({ request }) =>
        Promise.resolve(
          publicPageLocale(documentPathname(new URL(request.url).pathname))
        ),
    },
    i18next: { ...i18nextOptions, resources },
    plugins: [initReactI18next],
  })
