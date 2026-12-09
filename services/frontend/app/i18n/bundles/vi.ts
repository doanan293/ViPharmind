import viAdmin from "../resources/vi/admin.json"
import viAudit from "../resources/vi/audit.json"
import viAuth from "../resources/vi/auth.json"
import viChat from "../resources/vi/chat.json"
import viCitations from "../resources/vi/citations.json"
import viCollections from "../resources/vi/collections.json"
import viCommon from "../resources/vi/common.json"
import viErrors from "../resources/vi/errors.json"
import viLanding from "../resources/vi/landing.json"
import viOrganizations from "../resources/vi/organizations.json"
import viSettings from "../resources/vi/settings.json"

/** Every `vi` namespace; loaded on demand so a page ships only the language in use. */
export const viBundle = {
  admin: viAdmin,
  audit: viAudit,
  auth: viAuth,
  chat: viChat,
  citations: viCitations,
  collections: viCollections,
  common: viCommon,
  errors: viErrors,
  landing: viLanding,
  organizations: viOrganizations,
  settings: viSettings,
}

export default viBundle
