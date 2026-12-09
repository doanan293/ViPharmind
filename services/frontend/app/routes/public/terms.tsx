import { LegalPage } from "~/features/legal/components/LegalPage"
import { legalMeta } from "~/features/legal/lib/meta"
import { publicPageLoader } from "~/features/legal/lib/public-page-loader"

import type { Route } from "./+types/terms"

/** The page's locale and the public site URL for the canonical and hreflang links. */
export function loader({ context }: Route.LoaderArgs) {
  return publicPageLoader(context)
}

/** Description, canonical and hreflang links of the terms of use. */
export const meta: Route.MetaFunction = ({ loaderData }) =>
  loaderData === undefined
    ? []
    : legalMeta("terms", loaderData.locale, loaderData.siteUrl)

/** The terms of use at `/terms` (Vietnamese) and `/en/terms` (English). */
export default function TermsRoute({ loaderData }: Route.ComponentProps) {
  return <LegalPage document="terms" locale={loaderData.locale} />
}
