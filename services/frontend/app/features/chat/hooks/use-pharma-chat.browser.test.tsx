import type { ReactNode } from "react"
import { describe, expect, test, vi } from "vitest"
import { renderHook } from "vitest-browser-react"

import { getListConversationsInfiniteQueryKey } from "~/api/gen/endpoints"

import { recordedStreamHandler } from "../../../../tests/chat/stream-handler"
import { fixtureText } from "../../../../tests/chat/ui-stream-fixtures"
import { worker } from "../../../../tests/msw/browser"
import {
  createTestQueryClient,
  TestProviders,
} from "../../../../tests/utils/providers"
import { textOf } from "../lib/chat-messages"

import { usePharmaChat } from "./use-pharma-chat"

const FALLBACK =
  "Xin lỗi, hệ thống gặp lỗi khi xử lý câu hỏi về thuốc này. Bạn thử gửi lại sau ít phút."

function Providers({ children }: { children: ReactNode }) {
  return <TestProviders>{children}</TestProviders>
}

// The id the recorded stream announces in its `data-conversation` part.
const CONVERSATION_ID = "00000000000000000000000000000002"

const CONVERSATION = {
  id: CONVERSATION_ID,
  title: "Paracetamol",
  turn_count: 1,
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:00Z",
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

  test("finishing an answer in a listed conversation patches the sidebar and does not refetch it", async () => {
    worker.use(recordedStreamHandler(fixtureText("completed-with-citations")))
    const client = createTestQueryClient()
    const other = { ...CONVERSATION, id: "c0", title: "Ibuprofen" }
    client.setQueryData(getListConversationsInfiniteQueryKey(), {
      pages: [{ items: [other, CONVERSATION], next_cursor: null }],
      pageParams: [undefined],
    })
    const invalidate = vi.spyOn(client, "invalidateQueries")
    const { result, act } = await renderHook(
      () =>
        usePharmaChat({
          conversationId: CONVERSATION_ID,
          initialMessages: [],
          onProblem: vi.fn(),
        }),
      {
        wrapper: ({ children }: { children: ReactNode }) => (
          <TestProviders client={client}>{children}</TestProviders>
        ),
      }
    )

    await act(() => result.current.sendMessage({ text: "Paracetamol?" }))
    await vi.waitFor(() => expect(result.current.status).toBe("ready"))

    expect(invalidate).not.toHaveBeenCalled()
    const cached = client.getQueryData<{
      pages: { items: { id: string }[] }[]
    }>(getListConversationsInfiniteQueryKey())
    expect(cached?.pages[0]?.items.map((item) => item.id)).toEqual([
      CONVERSATION_ID,
      "c0",
    ])
  })
})
