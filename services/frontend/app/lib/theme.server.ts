import { createCookieSessionStorage } from "react-router"
import { createThemeSessionResolver } from "remix-themes"

import { ONE_YEAR_SECONDS } from "~/lib/time"

const DEV_THEME_SECRET = "vipharmind-theme-dev"

/** The cookie signing secret; production must set it, development falls back to a fixed one. */
function themeCookieSecret(): string {
  const secret = process.env.THEME_COOKIE_SECRET
  if (secret) {
    return secret
  }
  if (process.env.NODE_ENV === "production") {
    throw new Error("THEME_COOKIE_SECRET must be set in production")
  }
  return DEV_THEME_SECRET
}

/** remix-themes resolver backed by the signed, httpOnly `theme` cookie; read it in loaders and the theme action. */
export const themeSessionResolver = createThemeSessionResolver(
  createCookieSessionStorage({
    cookie: {
      name: "theme",
      path: "/",
      httpOnly: true,
      sameSite: "lax",
      secure: process.env.NODE_ENV === "production",
      maxAge: ONE_YEAR_SECONDS,
      // The cookie only holds "light" or "dark". React Router warns about unsigned
      // session cookies, so it is signed; the value is not sensitive.
      secrets: [themeCookieSecret()],
    },
  })
)
