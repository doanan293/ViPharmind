import type { ReactNode } from "react"
import { describe, expect, test, vi } from "vitest"
import { renderHook } from "vitest-browser-react"

import { recordedStreamHandler } from "../../../../tests/chat/stream-handler"
import { fixtureText } from "../../../../tests/chat/ui-stream-fixtures"
import { worker } from "../../../../tests/msw/browser"
import { TestProviders } from "../../../../tests/utils/providers"
import { textOf } from "../lib/chat-messages"

import { usePharmaChat } from "./use-pharma-chat"

const FALLBACK =
  "Xin lỗi, hệ thống gặp lỗi khi xử lý câu hỏi về thuốc này. Bạn thử gửi lại sau ít phút."

function Providers({ children }: { children: ReactNode }) {
  return <TestProviders>{children}</TestProviders>
}

describe("usePharmaChat", () => {
  test("a reset part drops the partial answer streamed before the fallback", async () => {
    worker.use(recordedStreamHandler(fixtureText("answer-failed")))
    const { result, act } = await renderHook(
      () =>
        usePharmaChat({
          conversationId: "c1",
          initialMessages: [],
          onProblem: vi.fn(),
        }),
      { wrapper: Providers }
    )

    await act(() => result.current.sendMessage({ text: "Paracetamol?" }))
    await vi.waitFor(() => expect(result.current.status).toBe("ready"))

    const answer = result.current.messages.at(-1)
    expect(answer?.role).toBe("assistant")
    expect(answer === undefined ? "" : textOf(answer)).toBe(FALLBACK)
    expect(answer?.parts.filter((part) => part.type === "text")).toHaveLength(1)
    expect(answer?.metadata?.status).toBe("error")
  })
})
