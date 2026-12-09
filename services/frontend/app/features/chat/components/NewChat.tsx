import { MessageSquareTextIcon } from "lucide-react"
import { useRef, useState } from "react"
import { useTranslation } from "react-i18next"
import { useNavigate } from "react-router"

import { updateConversation, useCreateConversation } from "~/api/gen/endpoints"
import {
  Empty,
  EmptyDescription,
  EmptyHeader,
  EmptyMedia,
  EmptyTitle,
} from "~/components/ui/empty"
import { toast } from "~/components/ui/toast"

import type { ChatLocationState } from "../lib/location-state"

import { Composer } from "./Composer"
import { type SourceScope, SourcesPopover } from "./SourcesPopover"

/**
 * The empty chat page with the composer and the sources picker. The first question creates
 * a conversation, saves the chosen sources, then moves to it with the question in the
 * location state for `ChatSession` to send.
 */
export function NewChat() {
  const { t } = useTranslation("chat")
  const navigate = useNavigate()
  const [draft, setDraft] = useState("")
  const [sources, setSources] = useState<SourceScope>(null)
  const createConversation = useCreateConversation()
  // One start at a time, and one conversation however many times saving the sources fails.
  const isStarting = useRef<boolean>(false)
  const createdId = useRef<string | null>(null)

  async function createOnce(): Promise<string | null> {
    if (createdId.current !== null) {
      return createdId.current
    }
    try {
      createdId.current = (await createConversation.mutateAsync(undefined)).id
    } catch {
      toast.add({ title: t("newChat.createFailed"), type: "error" })
    }
    return createdId.current
  }

  async function start(question: string) {
    if (isStarting.current) {
      return
    }
    isStarting.current = true
    try {
      await startConversation(question)
    } finally {
      isStarting.current = false
    }
  }

  async function startConversation(question: string) {
    const conversationId = await createOnce()
    if (conversationId === null) {
      return
    }
    if (sources !== null) {
      // The scope must be saved before the first question streams; without it the question
      // would search more than the user picked, so stop and keep the draft.
      try {
        await updateConversation(conversationId, { collection_ids: sources })
      } catch {
        toast.add({ title: t("scope.saveFailed"), type: "error" })
        return
      }
    }
    const state: ChatLocationState = { initialQuestion: question }
    await navigate(`/chat/${conversationId}`, { replace: true, state })
  }

  return (
    <div className="flex h-full min-h-0 flex-col">
      <Empty className="flex-1">
        <EmptyHeader>
          <EmptyMedia variant="icon">
            <MessageSquareTextIcon aria-hidden />
          </EmptyMedia>
          <EmptyTitle>{t("newChat.title")}</EmptyTitle>
          <EmptyDescription>{t("newChat.description")}</EmptyDescription>
        </EmptyHeader>
      </Empty>
      <Composer
        value={draft}
        onValueChange={setDraft}
        busy={false}
        disabled={createConversation.isPending}
        error={null}
        onSubmit={(question) => void start(question)}
        onStop={() => undefined}
        leading={<SourcesPopover value={sources} onChange={setSources} />}
      />
    </div>
  )
}
