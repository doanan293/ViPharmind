import { HttpResponse, http } from "msw"
import { describe, expect, test } from "vitest"
import { page } from "vitest/browser"
import { render } from "vitest-browser-react"

import { Toaster } from "~/components/ui/toast"

import { worker } from "../../../../tests/msw/browser"
import { TestProviders } from "../../../../tests/utils/providers"

import { PublishButton } from "./PublishButton"

/** A little over one poll interval, long enough to see whether polling went on. */
const POLL_WAIT_MS = 2500

function job(status: string) {
  return {
    id: "j1",
    collection_id: "c1",
    status,
    step: "bundle",
    progress: 10,
    attempts: 1,
    error: null,
    release_number: null,
    created_at: "2026-10-11T09:00:00Z",
    started_at: null,
    finished_at: null,
  }
}

describe("PublishButton", () => {
  test("stops polling and shows the translated error when the job cannot be read", async () => {
    let reads = 0
    worker.use(
      http.post("*/api/v1/collections/c1/publish", () =>
        HttpResponse.json(job("queued"), { status: 202 })
      ),
      http.get("*/api/v1/ingest-jobs/j1", () => {
        reads += 1
        return HttpResponse.json(
          {
            type: "urn:pharma-agent:problem:unknown",
            title: "boom",
            status: 500,
            code: "UNKNOWN",
          },
          {
            status: 500,
            headers: { "Content-Type": "application/problem+json" },
          }
        )
      })
    )
    await render(
      <TestProviders>
        <Toaster>
          <PublishButton collectionId="c1" />
        </Toaster>
      </TestProviders>
    )
    await page.getByRole("button", { name: "Xuất bản" }).click()

    await expect
      .element(page.getByRole("alert"))
      .toHaveTextContent("Đã xảy ra lỗi. Vui lòng thử lại.")
    await new Promise((resolve) => setTimeout(resolve, POLL_WAIT_MS))
    expect(reads).toBe(1)
    await expect
      .element(page.getByRole("button", { name: "Xuất bản" }))
      .toBeEnabled()
  })
})
