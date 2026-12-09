import type * as React from "react"
import { useTranslation } from "react-i18next"
import { Outlet } from "react-router"

import {
  readSidebarOpen,
  SidebarInset,
  SidebarProvider,
} from "~/components/ui/sidebar"
import { Spinner } from "~/components/ui/spinner"
import { requireUser, userContext } from "~/features/auth/lib/require-user"
import { AppSidebar } from "~/features/shell/components/AppSidebar"
import { SiteHeader } from "~/features/shell/components/SiteHeader"

import type { Route } from "./+types/layout"

/**
 * Runs once per navigation into the private area, before any loader: checks the session
 * and shares the user with the loaders through `userContext`.
 */
export const clientMiddleware: Route.ClientMiddlewareFunction[] = [
  async ({ request, context }) => {
    context.set(userContext, await requireUser(request))
  },
]

/**
 * Loads the signed-in user and the remembered sidebar state, redirecting to the login page (with `?next=`)
 * when the session has expired.
 */
export async function clientLoader({
  request,
  context,
}: Route.ClientLoaderArgs) {
  // The middleware already resolved the user for this navigation; on the hydration load
  // it may not have run, so fall back to the guard.
  return {
    user: context.get(userContext) ?? (await requireUser(request)),
    // The state the user left the sidebar in, restored after a reload.
    sidebarOpen: readSidebarOpen(),
  }
}

// Also run on hydration, so the first document load of /chat is guarded.
clientLoader.hydrate = true as const

/** The loading screen shown while the user is checked on the first document load. */
export function HydrateFallback() {
  const { t } = useTranslation("common")
  return (
    <main className="flex min-h-svh items-center justify-center gap-2 text-sm text-muted-foreground">
      <Spinner />
      <span>{t("actions.loading")}</span>
    </main>
  )
}

// The site header of the dashboard-01 block reads its height from this variable; the chat
// page sizes itself as the viewport minus 3rem.
const SHELL_STYLE: React.CSSProperties & { "--header-height": string } = {
  "--header-height": "3rem",
}

/** The app shell around every private page: sidebar, header and the page below them. */
export default function AppLayout({ loaderData }: Route.ComponentProps) {
  return (
    <SidebarProvider defaultOpen={loaderData.sidebarOpen} style={SHELL_STYLE}>
      <AppSidebar user={loaderData.user} />
      <SidebarInset>
        <SiteHeader />
        <Outlet />
      </SidebarInset>
    </SidebarProvider>
  )
}
