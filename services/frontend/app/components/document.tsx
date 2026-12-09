import { type ReactNode, useEffect } from "react"
import { useTranslation } from "react-i18next"
import { useTheme } from "remix-themes"

import { mirrorTheme } from "~/lib/theme-cookie"

/**
 * The `<html>` element with the current language, text direction and theme class; the root
 * layout wraps the page in it. Also mirrors the user's own theme choice into a plain cookie.
 */
export function Document({ children }: { children: ReactNode }) {
  const { i18n } = useTranslation()
  const [theme, , metadata] = useTheme()

  // Keep a client-readable copy of the user's own choice for prerendered pages.
  useEffect(() => {
    void mirrorTheme(metadata.definedBy === "USER" ? theme : null)
  }, [theme, metadata.definedBy])

  return (
    <html
      lang={i18n.language}
      dir={i18n.dir(i18n.language)}
      className={theme ?? undefined}
      // The boot script may set the saved theme class before React hydrates.
      suppressHydrationWarning
    >
      {children}
    </html>
  )
}
