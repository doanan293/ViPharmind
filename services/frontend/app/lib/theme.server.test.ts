import { Theme } from "remix-themes"
import { afterEach, describe, expect, test, vi } from "vitest"

import { themeSessionResolver } from "~/lib/theme.server"

function requestWithCookie(cookie: string | null): Request {
  return new Request("http://localhost/", {
    headers: cookie === null ? {} : { Cookie: cookie },
  })
}

describe("themeSessionResolver", () => {
  test("has no theme until the user picks one", async () => {
    const session = await themeSessionResolver(requestWithCookie(null))
    expect(session.getTheme()).toBeNull()
  })

  test("round-trips the chosen theme through the signed cookie", async () => {
    const session = await themeSessionResolver(requestWithCookie(null))
    session.setTheme(Theme.DARK)
    const setCookie = await session.commit()

    expect(setCookie).toMatch(/^theme=/)
    const cookiePair = setCookie.split(";")[0] ?? ""
    const next = await themeSessionResolver(requestWithCookie(cookiePair))
    expect(next.getTheme()).toBe(Theme.DARK)
  })

  test("ignores a cookie that was not signed by the server", async () => {
    const session = await themeSessionResolver(
      requestWithCookie("theme=eyJ0aGVtZSI6ImRhcmsifQ%3D%3D")
    )
    expect(session.getTheme()).toBeNull()
  })
})

describe("theme cookie secret", () => {
  afterEach(() => {
    vi.unstubAllEnvs()
    vi.resetModules()
  })

  test("refuses to start in production without THEME_COOKIE_SECRET", async () => {
    vi.stubEnv("NODE_ENV", "production")
    vi.stubEnv("THEME_COOKIE_SECRET", "")
    vi.resetModules()

    await expect(import("~/lib/theme.server")).rejects.toThrow(
      /THEME_COOKIE_SECRET/
    )
  })

  test("starts in production when the secret is set", async () => {
    vi.stubEnv("NODE_ENV", "production")
    vi.stubEnv("THEME_COOKIE_SECRET", "a-real-secret")
    vi.resetModules()

    await expect(import("~/lib/theme.server")).resolves.toBeDefined()
  })
})
