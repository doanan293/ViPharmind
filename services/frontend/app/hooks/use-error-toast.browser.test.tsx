import type { ReactNode } from "react"
import { describe, expect, test, vi } from "vitest"
import { renderHook } from "vitest-browser-react"

import { ApiError } from "~/api/problem"
import { toast } from "~/components/ui/toast"

import { TestProviders } from "../../tests/utils/providers"

import { useErrorToast } from "./use-error-toast"

function Providers({ children }: { children: ReactNode }) {
  return <TestProviders>{children}</TestProviders>
}

describe("useErrorToast", () => {
  test("shows the translated message of a problem code as an error toast", async () => {
    const add = vi.spyOn(toast, "add")
    const { result } = await renderHook(() => useErrorToast(), {
      wrapper: Providers,
    })

    result.current(
      new ApiError({ status: 429, code: "RATE_LIMITED", title: "Too many" })
    )

    expect(add).toHaveBeenCalledWith({
      type: "error",
      title: "Bạn thao tác quá nhanh. Vui lòng thử lại sau.",
    })
  })

  test("keeps the same function between renders", async () => {
    const { result, rerender } = await renderHook(() => useErrorToast(), {
      wrapper: Providers,
    })
    const first = result.current

    await rerender()

    expect(result.current).toBe(first)
  })
})
