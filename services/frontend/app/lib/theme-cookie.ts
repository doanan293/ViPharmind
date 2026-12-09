import { isTheme, type Theme } from "remix-themes"

import { MILLISECONDS_PER_SECOND, ONE_YEAR_SECONDS } from "~/lib/time"

/**
 * Name of the plain cookie that mirrors the signed, httpOnly `theme` cookie. Prerendered
 * pages are built without a request, so only the browser can tell them the saved theme.
 */
export const THEME_MIRROR_COOKIE = "theme-pref"

/**
 * Inline script for pages that were rendered without the user's cookie: puts the saved
 * theme on `<html>` before first paint. Must stay self-contained (it is not bundled).
 */
export const THEME_BOOT_SCRIPT = `(() => {
  const match = document.cookie.match(/(?:^|; )${THEME_MIRROR_COOKIE}=(light|dark)/)
  if (match) document.documentElement.classList.add(match[1])
})()`

/**
 * Reads the mirrored theme out of a `document.cookie` string.
 *
 * @param cookies - The raw cookie header value.
 * @returns The saved theme, or `null` when none is saved or the value is not a theme.
 */
export function readMirroredTheme(cookies: string): Theme | null {
  const pair = cookies
    .split("; ")
    .find((part) => part.startsWith(`${THEME_MIRROR_COOKIE}=`))
  const value = pair?.slice(THEME_MIRROR_COOKIE.length + 1)
  return isTheme(value) ? value : null
}

/**
 * Saves the user's chosen theme in the mirror cookie, or removes it for `null`
 * (follow the system setting).
 *
 * @param theme - The theme the user picked, or `null` for none.
 */
export async function mirrorTheme(theme: Theme | null): Promise<void> {
  if (!("cookieStore" in globalThis)) {
    // Safari before 18.4 and Firefox before 140: the saved theme still lives in the signed cookie.
    return
  }
  if (theme === null) {
    await cookieStore.delete({ name: THEME_MIRROR_COOKIE, path: "/" })
    return
  }
  await cookieStore.set({
    name: THEME_MIRROR_COOKIE,
    value: theme,
    path: "/",
    sameSite: "lax",
    expires: Date.now() + ONE_YEAR_SECONDS * MILLISECONDS_PER_SECOND,
  })
}
