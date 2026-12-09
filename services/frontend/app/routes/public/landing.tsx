import { LandingPage } from "~/features/landing/components/LandingPage"
import { landingMeta } from "~/features/landing/lib/meta"
import { SiteFooter } from "~/features/legal/components/SiteFooter"
import { publicPageLoader } from "~/features/legal/lib/public-page-loader"
import { getInstance } from "~/i18n/middleware.server"

import type { Route } from "./+types/landing"

/**
 * The landing page's locale, translated title and description, and the public site URL for
 * absolute links in the meta tags.
 */
export function loader({ context }: Route.LoaderArgs) {
  const page = publicPageLoader(context)
  const t = getInstance(context).getFixedT(page.locale, "landing")

  return {
    ...page,
    title: t("meta.title"),
    description: t("meta.description"),
  }
}

/** Title, description, Open Graph and hreflang tags of the landing page. */
export const meta: Route.MetaFunction = ({ loaderData }) =>
  loaderData === undefined ? [] : landingMeta(loaderData)

/** The public landing page at `/` (Vietnamese) and `/en/` (English). */
export default function Landing({ loaderData }: Route.ComponentProps) {
  return (
    <>
      <LandingPage locale={loaderData.locale} />
      <SiteFooter locale={loaderData.locale} />
    </>
  )
}
