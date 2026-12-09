import { HttpResponse, http } from "msw"
import type { ComponentType } from "react"
import { createRoutesStub } from "react-router"
import { ThemeProvider } from "remix-themes"
import { describe, expect, test, vi } from "vitest"
import { page } from "vitest/browser"
import { render } from "vitest-browser-react"

import { Toaster } from "~/components/ui/toast"
import { AdminOverview } from "~/features/admin/components/AdminOverview"
import { CollectionsSection } from "~/features/admin/components/CollectionsSection"
import { JobsSection } from "~/features/admin/components/JobsSection"
import { OrganizationsSection } from "~/features/admin/components/OrganizationsSection"
import { UserConversationsSheet } from "~/features/admin/components/UserConversationsSheet"
import { UsersSection } from "~/features/admin/components/UsersSection"
import { MyActivity } from "~/features/audit/components/MyActivity"
import { CollectionsPage } from "~/features/collections/components/CollectionsPage"
import { ColloquialTab } from "~/features/collections/components/ColloquialTab"
import { DocumentsTab } from "~/features/collections/components/DocumentsTab"
import { GlossaryTab } from "~/features/collections/components/GlossaryTab"
import { ReleasesTab } from "~/features/collections/components/ReleasesTab"
import { MembersTab } from "~/features/organizations/components/MembersTab"
import { OrganizationsPage } from "~/features/organizations/components/OrganizationsPage"
import { OrgCollectionsTab } from "~/features/organizations/components/OrgCollectionsTab"
import { SettingsPage } from "~/features/settings/components/SettingsPage"

import { worker } from "../../tests/msw/browser"
import { TestProviders } from "../../tests/utils/providers"

const VIEWER = { role: "owner", superadmin: false } as const

const USER = {
  id: "u1",
  display_name: "An",
  email: null,
  phone_number: null,
  is_active: true,
  is_superadmin: false,
  created_at: null,
  collection_quota: null,
  text_quota_bytes: null,
}

function OrgCollections() {
  return <OrgCollectionsTab organizationId="o1" viewer={VIEWER} />
}

function OrgMembers() {
  return <MembersTab organizationId="o1" viewer={VIEWER} currentUserId="u1" />
}

function Documents() {
  return <DocumentsTab collectionId="c1" editable />
}

function Releases() {
  return <ReleasesTab collectionId="c1" editable />
}

function Glossary() {
  return <GlossaryTab collectionId="c1" editable />
}

function Colloquial() {
  return <ColloquialTab collectionId="c1" editable />
}

function UserConversations() {
  return <UserConversationsSheet user={USER} onClose={() => undefined} />
}

/** Every list the review named, as a page that loads its data from the API on mount. */
const LISTS: [string, ComponentType][] = [
  ["collections page", CollectionsPage],
  ["organizations page", OrganizationsPage],
  ["organization collections", OrgCollections],
  ["organization members", OrgMembers],
  ["documents", Documents],
  ["releases", Releases],
  ["glossary", Glossary],
  ["colloquial names", Colloquial],
  ["admin users", UsersSection],
  ["admin organizations", OrganizationsSection],
  ["admin collections", CollectionsSection],
  ["admin jobs", JobsSection],
  ["admin overview", AdminOverview],
  ["admin user conversations", UserConversations],
  ["activity log", MyActivity],
  ["settings", SettingsPage],
]

function failEverything() {
  let reads = 0
  worker.use(
    http.get("*/api/v1/*", () => {
      reads += 1
      return HttpResponse.json(
        {
          type: "urn:pharma-agent:problem:unknown",
          title: "boom",
          status: 403,
          code: "CSRF_FAILED",
        },
        {
          status: 403,
          headers: { "Content-Type": "application/problem+json" },
        }
      )
    })
  )
  return () => reads
}

describe("lists that fail to load", () => {
  test.each(LISTS)("%s shows an alert with a retry", async (_name, List) => {
    const reads = failEverything()
    const Stub = createRoutesStub([{ path: "/", Component: List }])
    await render(
      <TestProviders>
        <ThemeProvider specifiedTheme={null} themeAction="/actions/theme">
          <Toaster>
            <Stub />
          </Toaster>
        </ThemeProvider>
      </TestProviders>
    )

    await expect
      .element(
        page
          .getByText("Phiên làm việc không hợp lệ. Vui lòng tải lại trang.")
          .first()
      )
      .toBeVisible()
    const before = reads()
    await page.getByRole("button", { name: "Thử lại" }).first().click()
    await vi.waitFor(() => expect(reads()).toBeGreaterThan(before))
  })
})
