import type { MiddlewareFunction } from "react-router"

/** Requests the same-origin proxy forwards to the backend; they render no page, so no language. */
const API_PREFIX = "/api/"

/**
 * Runs `middleware` for page requests only. `/api/*` requests go straight to the proxy
 * route, so detecting a locale and building an i18n instance for them is wasted work.
 */
export function exceptApiRequests<Context>(
  middleware: MiddlewareFunction<Context>
): MiddlewareFunction<Context> {
  return (args, next) =>
    new URL(args.request.url).pathname.startsWith(API_PREFIX)
      ? next()
      : middleware(args, next)
}
