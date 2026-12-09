import enAdmin from "../resources/en/admin.json"
import enAudit from "../resources/en/audit.json"
import enAuth from "../resources/en/auth.json"
import enChat from "../resources/en/chat.json"
import enCitations from "../resources/en/citations.json"
import enCollections from "../resources/en/collections.json"
import enCommon from "../resources/en/common.json"
import enErrors from "../resources/en/errors.json"
import enLanding from "../resources/en/landing.json"
import enOrganizations from "../resources/en/organizations.json"
import enSettings from "../resources/en/settings.json"

/** Every `en` namespace; loaded on demand so a page ships only the language in use. */
export const enBundle = {
  admin: enAdmin,
  audit: enAudit,
  auth: enAuth,
  chat: enChat,
  citations: enCitations,
  collections: enCollections,
  common: enCommon,
  errors: enErrors,
  landing: enLanding,
  organizations: enOrganizations,
  settings: enSettings,
}

export default enBundle
