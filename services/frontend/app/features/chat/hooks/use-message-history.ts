import type {
  InfiniteData,
  UseInfiniteQueryResult,
} from "@tanstack/react-query"
import { useEffect } from "react"
import { useNavigate } from "react-router"

import { useListMessagesInfinite } from "~/api/gen/endpoints"
import type { MessagePage, Problem } from "~/api/gen/schemas"
import { isApiError } from "~/api/problem"
import { useErrorToast } from "~/hooks/use-error-toast"
import { cursorPaging } from "~/lib/paging"

const HISTORY_PAGE_SIZE = 30

/** The paged message history query of one conversation, newest page first. */
export type MessageHistory = UseInfiniteQueryResult<
  InfiniteData<MessagePage, string | null | undefined> | undefined,
  Problem | null
>

/**
 * Loads a conversation's messages page by page, newest first, once per mount (no refetch on
 * focus or reconnect). When the conversation does not exist it shows a toast and goes to
 * `/chat`; `notFound` tells the caller to render nothing meanwhile.
 */
export function useMessageHistory(conversationId: string): {
  history: MessageHistory
  notFound: boolean
} {
  const showError = useErrorToast()
  const navigate = useNavigate()
  // The annotation picks the overload without initial data, where `data` can be missing.
  const history: MessageHistory = useListMessagesInfinite(
    conversationId,
    { limit: HISTORY_PAGE_SIZE },
    {
      query: {
        ...cursorPaging,
        staleTime: Number.POSITIVE_INFINITY,
        gcTime: 0,
        refetchOnWindowFocus: false,
        refetchOnReconnect: false,
      },
    }
  )
  const { error } = history
  const notFound = isApiError(error) && error.code === "CONVERSATION_NOT_FOUND"

  useEffect(() => {
    if (!notFound) {
      return
    }
    showError(error)
    void navigate("/chat", { replace: true })
  }, [notFound, error, navigate, showError])

  return { history, notFound }
}
