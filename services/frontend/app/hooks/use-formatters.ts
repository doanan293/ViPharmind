import { useMemo } from "react"
import { useTranslation } from "react-i18next"

/** The locale formatters of the active language, shared by every list and form. */
export type Formatters = {
  /** Plain numbers with the language's grouping. */
  number: Intl.NumberFormat
  /** A date such as "9 Dec 2026". */
  date: Intl.DateTimeFormat
  /** A date and time such as "9 Dec 2026, 18:30". */
  dateTime: Intl.DateTimeFormat
}

/**
 * Number and date formatters for the active UI language. They are built once per language,
 * not on every render, and change when the user switches language.
 */
export function useFormatters(): Formatters {
  const { i18n } = useTranslation()
  const language = i18n.language
  return useMemo(
    () => ({
      number: new Intl.NumberFormat(language),
      date: new Intl.DateTimeFormat(language, { dateStyle: "medium" }),
      dateTime: new Intl.DateTimeFormat(language, {
        dateStyle: "medium",
        timeStyle: "short",
      }),
    }),
    [language]
  )
}
