import { useEffect, useState } from "react"
import { useTranslation } from "react-i18next"

import { retryAfterOf } from "~/api/problem"
import { Button } from "~/components/ui/button"
import { FieldError } from "~/components/ui/field"
import { useCountdown } from "~/hooks/use-countdown"
import { apiErrorMessage } from "~/i18n/error-message"

/** The backend's minimum gap between two codes to the same address. */
const RESEND_COOLDOWN_SECONDS = 60

/**
 * "Resend code" link with a cooldown: it waits the backend's gap after a send, or the 429's
 * Retry-After. `onResend` must reject with the API error when the send fails.
 */
export function ResendCodeButton({
  onResend,
  sendError = null,
}: {
  onResend: () => Promise<void>
  /** Why the code asked for before this button appeared was not sent, if it was not. */
  sendError?: unknown
}) {
  const { t } = useTranslation("common")
  const { t: tErrors } = useTranslation("errors")
  const { secondsLeft, start } = useCountdown()
  const [pending, setPending] = useState(false)
  const [error, setError] = useState<string | null>(() =>
    sendError === null || retryAfterOf(sendError) !== undefined
      ? null
      : apiErrorMessage(sendError, tErrors)
  )

  useEffect(() => {
    if (sendError === null) {
      start(RESEND_COOLDOWN_SECONDS)
    } else {
      // An earlier code is still on its way; wait as long as the server asks.
      const wait = retryAfterOf(sendError)
      if (wait !== undefined) {
        start(wait)
      }
    }
  }, [sendError, start])

  async function resend() {
    setPending(true)
    setError(null)
    try {
      await onResend()
      start(RESEND_COOLDOWN_SECONDS)
    } catch (caught) {
      const wait = retryAfterOf(caught)
      if (wait !== undefined) {
        start(wait)
      }
      setError(apiErrorMessage(caught, tErrors))
    } finally {
      setPending(false)
    }
  }

  return (
    <div className="flex flex-col items-start gap-1 text-sm">
      <Button
        type="button"
        variant="link"
        className="h-auto p-0"
        disabled={pending || secondsLeft > 0}
        onClick={() => void resend()}
      >
        {secondsLeft > 0
          ? t("code.resendIn", { seconds: secondsLeft })
          : t("code.resend")}
      </Button>
      {error === null ? null : <FieldError>{error}</FieldError>}
    </div>
  )
}
