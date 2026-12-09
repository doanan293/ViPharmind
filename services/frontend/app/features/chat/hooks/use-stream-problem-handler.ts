import { useCallback } from "react"
import { useTranslation } from "react-i18next"
import { useLocation, useNavigate } from "react-router"

import type { ApiError } from "~/api/problem"
import { useErrorToast } from "~/hooks/use-error-toast"
import { apiErrorMessage } from "~/i18n/error-message"

const HTTP_UNAUTHORIZED = 401
const HTTP_SERVICE_UNAVAILABLE = 503

/** What `useStreamProblemHandler` changes in the chat session when a stream fails. */
export type StreamProblemActions = {
  /** Puts the question that failed back into the composer. */
  restoreDraft: () => void
  setComposerError: (message: string) => void
  setAgentUnavailable: (unavailable: boolean) => void
}

/**
 * Returns the reaction to a problem+json stream error: sign in again on 401, leave a
 * conversation that no longer exists, show the agent banner on 503, and otherwise show the
 * translated error (by problem `code`, never the backend text) under the composer. The failed question always goes back into the composer.
 */
export function useStreamProblemHandler({
  restoreDraft,
  setComposerError,
  setAgentUnavailable,
}: StreamProblemActions): (problem: ApiError) => void {
  const showError = useErrorToast()
  const { t: tErrors } = useTranslation("errors")
  const navigate = useNavigate()
  const location = useLocation()
  const returnTo = location.pathname + location.search

  return useCallback(
    (problem: ApiError) => {
      restoreDraft()
      if (problem.status === HTTP_UNAUTHORIZED) {
        void navigate(`/login?next=${encodeURIComponent(returnTo)}`)
      } else if (problem.code === "CONVERSATION_NOT_FOUND") {
        showError(problem)
        void navigate("/chat", { replace: true })
      } else if (problem.status === HTTP_SERVICE_UNAVAILABLE) {
        setAgentUnavailable(true)
      } else {
        setComposerError(apiErrorMessage(problem, tErrors))
      }
    },
    [
      restoreDraft,
      setComposerError,
      setAgentUnavailable,
      navigate,
      returnTo,
      tErrors,
      showError,
    ]
  )
}
