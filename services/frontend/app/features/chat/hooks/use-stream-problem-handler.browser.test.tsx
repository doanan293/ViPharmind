import { MemoryRouter } from "react-router"
import { describe, expect, test, vi } from "vitest"
import { renderHook } from "vitest-browser-react"

import { ApiError } from "~/api/problem"

import { TestProviders } from "../../../../tests/utils/providers"

import { useStreamProblemHandler } from "./use-stream-problem-handler"

describe("useStreamProblemHandler", () => {
  test("shows the translated text of the problem code, never the raw backend detail", async () => {
    const setComposerError = vi.fn<(message: string) => void>()
    const { result } = await renderHook(
      () =>
        useStreamProblemHandler({
          restoreDraft: vi.fn<() => void>(),
          setComposerError,
          setAgentUnavailable: vi.fn<(unavailable: boolean) => void>(),
        }),
      {
        wrapper: ({ children }) => (
          <TestProviders>
            <MemoryRouter>{children}</MemoryRouter>
          </TestProviders>
        ),
      }
    )

    result.current(
      new ApiError({
        status: 409,
        code: "QUOTA_EXCEEDED",
        title: "Quota exceeded",
        detail: "user 7f3 used 51 of 50 questions on node-2",
      })
    )

    expect(setComposerError).toHaveBeenCalledExactlyOnceWith(
      "Bạn đã dùng hết hạn mức."
    )
  })
})
