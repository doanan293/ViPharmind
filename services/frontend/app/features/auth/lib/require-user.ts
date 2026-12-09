import { createContext, redirect } from "react-router"

import type { AccountView } from "~/api/gen/schemas"
import { HttpStatus } from "~/api/http-status"
import { isApiError } from "~/api/problem"
import { getQueryClient } from "~/api/query-client"
import { currentUserQueryOptions } from "~/features/auth/lib/current-user"

/**
 * The account the private layout's middleware resolved for this navigation; child loaders
 * and the layout loader read it instead of asking the API again.
 */
export const userContext = createContext<AccountView | null>(null)

/**
 * Route loader guard: resolves the signed-in account (cached for the query's stale time, then fetched again), or throws a redirect to /login that
 * comes back to the requested path once the user signs in.
 */
export async function requireUser(request: Request): Promise<AccountView> {
  try {
    return await getQueryClient().fetchQuery(currentUserQueryOptions())
  } catch (error) {
    if (isApiError(error) && error.status === HttpStatus.UNAUTHORIZED) {
      const url = new URL(request.url)
      throw redirect(
        `/login?next=${encodeURIComponent(url.pathname + url.search)}`
      )
    }
    throw error
  }
}
