import { LegalPage } from "~/features/legal/components/LegalPage"
import { legalMeta } from "~/features/legal/lib/meta"
import { publicPageLoader } from "~/features/legal/lib/public-page-loader"

import type { Route } from "./+types/privacy"

/** The page's locale and the public site URL for the canonical and hreflang links. */
export function loader({ context }: Route.LoaderArgs) {
  return publicPageLoader(context)
}

/** Description, canonical and hreflang links of the privacy policy. */
export const meta: Route.MetaFunction = ({ loaderData }) =>
  loaderData === undefined
    ? []
    : legalMeta("privacy", loaderData.locale, loaderData.siteUrl)

/** The privacy policy at `/privacy` (Vietnamese) and `/en/privacy` (English). */
export default function PrivacyRoute({ loaderData }: Route.ComponentProps) {
  return <LegalPage document="privacy" locale={loaderData.locale} />
}
