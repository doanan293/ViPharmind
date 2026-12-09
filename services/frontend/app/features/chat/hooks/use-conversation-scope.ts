import { useQueryClient } from "@tanstack/react-query"
import { useRef } from "react"
import { useTranslation } from "react-i18next"

import {
  getGetConversationQueryKey,
  updateConversation,
} from "~/api/gen/endpoints"
import { toast } from "~/components/ui/toast"
import { replaceConversationInCache } from "~/features/conversations/lib/conversation-cache"

import type { SourceScope } from "../components/SourcesPopover"

/**
 * Returns a function that saves the sources of a conversation. The pick shows at once; saves
 * run one after another and a pick made while one is in flight replaces any older waiting
 * pick, so the server always ends with the last pick. A failed save reloads the server's
 * value and shows a toast.
 */
export function useConversationScope(
  conversationId: string
): (scope: SourceScope) => void {
  const { t } = useTranslation("chat")
  const queryClient = useQueryClient()
  const key = getGetConversationQueryKey(conversationId)
  const waiting = useRef<{ scope: SourceScope } | null>(null)
  const isSaving = useRef<boolean>(false)

  async function saveWaiting() {
    if (isSaving.current) {
      return
    }
    isSaving.current = true
    try {
      while (waiting.current !== null) {
        const { scope } = waiting.current
        waiting.current = null
        const updated = await updateConversation(conversationId, {
          collection_ids: scope,
        })
        replaceConversationInCache(queryClient, updated)
        if (waiting.current === null) {
          queryClient.setQueryData(key, updated)
        }
      }
    } catch {
      waiting.current = null
      toast.add({ type: "error", title: t("scope.saveFailed") })
      await queryClient.invalidateQueries({ queryKey: key })
    } finally {
      isSaving.current = false
    }
  }

  return (scope: SourceScope) => {
    const before = queryClient.getQueryData(key)
    if (before !== undefined) {
      queryClient.setQueryData(key, { ...before, collection_ids: scope })
    }
    waiting.current = { scope }
    void saveWaiting()
  }
}
