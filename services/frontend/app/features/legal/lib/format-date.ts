import type { Language } from "~/i18n/config"

/**
 * Formats the ISO date a legal text was last updated.
 *
 * The date has no time of day, so it is read and written in UTC: the server and every
 * reader's browser then show the same day and hydration matches.
 *
 * @param isoDate - A date such as `2026-01-01`.
 * @param locale - The page language.
 * @returns The long form of the date in `locale`.
 */
export function formatLegalDate(isoDate: string, locale: Language): string {
  return new Intl.DateTimeFormat(locale, {
    dateStyle: "long",
    timeZone: "UTC",
  }).format(new Date(isoDate))
}
