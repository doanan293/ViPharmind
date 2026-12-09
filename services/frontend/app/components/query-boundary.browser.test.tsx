import { describe, expect, test, vi } from "vitest"
import { page } from "vitest/browser"
import { render } from "vitest-browser-react"

import { ApiError } from "~/api/problem"
import { QueryBoundary } from "~/components/query-boundary"

import { TestProviders } from "../../tests/utils/providers"

type Query = Parameters<typeof QueryBoundary<string[]>>[0]["query"]

function query(overrides: Partial<Query>): Query {
  return {
    data: undefined,
    isError: false,
    error: null,
    refetch: vi.fn<() => unknown>(),
    ...overrides,
  }
}

function show(current: Query) {
  return render(
    <TestProviders>
      <QueryBoundary query={current}>
        {(items) => <p>{items.join(", ")}</p>}
      </QueryBoundary>
    </TestProviders>
  )
}

describe("QueryBoundary", () => {
  test("shows the data once it is there", async () => {
    await show(query({ data: ["a", "b"] }))
    await expect.element(page.getByText("a, b")).toBeVisible()
  })

  test("shows progress while nothing has loaded", async () => {
    await show(query({}))
    expect(document.querySelector('[data-slot="spinner"]')).not.toBeNull()
  })

  test("shows the translated error with a retry that refetches", async () => {
    const refetch = vi.fn<() => unknown>()
    await show(
      query({
        isError: true,
        error: new ApiError({
          status: 403,
          code: "CSRF_FAILED",
          title: "raw backend title",
        }),
        refetch,
      })
    )
    await expect
      .element(
        page.getByText("Phiên làm việc không hợp lệ. Vui lòng tải lại trang.")
      )
      .toBeVisible()
    await page.getByRole("button", { name: "Thử lại" }).click()
    expect(refetch).toHaveBeenCalledOnce()
  })

  test("keeps showing loaded data when a later refresh fails", async () => {
    await show(query({ data: ["a"], isError: true, error: new Error("x") }))
    await expect.element(page.getByText("a")).toBeVisible()
    expect(document.querySelector('[role="alert"]')).toBeNull()
  })
})
