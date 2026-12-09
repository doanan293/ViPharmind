import type { InfiniteData, QueryClient } from "@tanstack/react-query"

import {
  getListConversationsInfiniteQueryKey,
  getListMessagesInfiniteQueryKey,
} from "~/api/gen/endpoints"
import type {
  ConversationPage,
  ConversationView,
  MessageFeedback,
  MessagePage,
} from "~/api/gen/schemas"

type Cursor = string | null | undefined

function mapConversationItems(
  queryClient: QueryClient,
  update: (items: ConversationView[]) => ConversationView[]
): void {
  queryClient.setQueriesData<InfiniteData<ConversationPage, Cursor>>(
    { queryKey: getListConversationsInfiniteQueryKey() },
    (data) =>
      data === undefined
        ? data
        : {
            ...data,
            pages: data.pages.map((page) => ({
              ...page,
              items: update(page.items),
            })),
          }
  )
}

/**
 * Sets a conversation's title in every cached conversation list page.
 * Returns false when no cached page holds it, so the caller can refetch.
 */
export function updateConversationTitle(
  queryClient: QueryClient,
  conversation: { id: string; title: string }
): boolean {
  let found = false
  mapConversationItems(queryClient, (items) =>
    items.map((item) => {
      if (item.id !== conversation.id) {
        return item
      }
      found = true
      return { ...item, title: conversation.title }
    })
  )
  return found
}

/**
 * Moves a conversation to the top of the first cached list page and stamps it as just
 * updated, as the server orders the list by last activity. Returns false when no cached
 * page holds it, so the caller can refetch.
 */
export function touchConversation(
  queryClient: QueryClient,
  conversationId: string
): boolean {
  let found = false
  queryClient.setQueriesData<InfiniteData<ConversationPage, Cursor>>(
    { queryKey: getListConversationsInfiniteQueryKey() },
    (data) => {
      const current = data?.pages
        .flatMap((page) => page.items)
        .find((item) => item.id === conversationId)
      if (data === undefined || current === undefined) {
        return data
      }
      found = true
      const touched = { ...current, updated_at: new Date().toISOString() }
      return {
        ...data,
        pages: data.pages.map((page, index) => {
          const rest = page.items.filter((item) => item.id !== conversationId)
          return { ...page, items: index === 0 ? [touched, ...rest] : rest }
        }),
      }
    }
  )
  return found
}

/** Replaces a conversation in every cached list page with the server's view of it. */
export function replaceConversationInCache(
  queryClient: QueryClient,
  conversation: ConversationView
): void {
  mapConversationItems(queryClient, (items) =>
    items.map((item) => (item.id === conversation.id ? conversation : item))
  )
}

/** Drops a conversation from every cached list page, e.g. after deleting it. */
export function removeConversationFromCache(
  queryClient: QueryClient,
  conversationId: string
): void {
  mapConversationItems(queryClient, (items) =>
    items.filter((item) => item.id !== conversationId)
  )
}

/** Marks the cached conversation lists stale so they refetch; resolves when done. */
export function invalidateConversations(
  queryClient: QueryClient
): Promise<void> {
  return queryClient.invalidateQueries({
    queryKey: getListConversationsInfiniteQueryKey(),
  })
}

/**
 * Sets the feedback stored on one message in the cached message pages of a
 * conversation; `null` clears it.
 */
export function setMessageFeedbackInCache(
  queryClient: QueryClient,
  conversationId: string,
  messageId: string,
  feedback: MessageFeedback | null
): void {
  queryClient.setQueriesData<InfiniteData<MessagePage, Cursor>>(
    { queryKey: getListMessagesInfiniteQueryKey(conversationId) },
    (data) =>
      data === undefined
        ? data
        : {
            ...data,
            pages: data.pages.map((page) => ({
              ...page,
              items: page.items.map((item) =>
                item.id === messageId
                  ? { ...item, metadata: { ...item.metadata, feedback } }
                  : item
              ),
            })),
          }
  )
}
