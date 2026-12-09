import { renderToString } from "react-dom/server"
import { Theme } from "remix-themes"
import { afterEach, describe, expect, test } from "vitest"

import {
  mirrorTheme,
  readMirroredTheme,
  THEME_BOOT_SCRIPT,
} from "~/lib/theme-cookie"

afterEach(async () => {
  await mirrorTheme(null)
  document.documentElement.className = ""
})

describe("theme mirror cookie", () => {
  test("remembers the chosen theme for scripts that run before React", async () => {
    await mirrorTheme(Theme.DARK)
    expect(readMirroredTheme(document.cookie)).toBe(Theme.DARK)
  })

  test("forgets the theme when the user goes back to the system setting", async () => {
    await mirrorTheme(Theme.DARK)
    await mirrorTheme(null)
    expect(readMirroredTheme(document.cookie)).toBeNull()
  })

  test("ignores a cookie value that is not a theme", () => {
    expect(readMirroredTheme("theme-pref=sepia; other=1")).toBeNull()
  })
})

describe("theme boot script", () => {
  test("applies a saved dark theme to a prerendered page before paint", async () => {
    await mirrorTheme(Theme.DARK)

    new Function(THEME_BOOT_SCRIPT)()

    expect(document.documentElement.classList.contains("dark")).toBe(true)
  })

  test("leaves the page alone when no theme was saved", () => {
    new Function(THEME_BOOT_SCRIPT)()

    expect(document.documentElement.className).toBe("")
  })
})

describe("theme boot script markup", () => {
  test("is rendered into the page without HTML escaping", () => {
    expect(renderToString(<script>{THEME_BOOT_SCRIPT}</script>)).toBe(
      `<script>${THEME_BOOT_SCRIPT}</script>`
    )
  })
})
