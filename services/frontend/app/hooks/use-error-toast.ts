import { useCallback } from "react"
import { useTranslation } from "react-i18next"

import { toast } from "~/components/ui/toast"
import { apiErrorMessage } from "~/i18n/error-message"

/**
 * A stable function that shows a failed request as an error toast, worded from the problem `code`.
 * Pass it to a mutation's `onError` or call it from a `catch`.
 */
export function useErrorToast(): (error: unknown) => void {
  const { t } = useTranslation("errors")
  return useCallback(
    (error: unknown) => {
      toast.add({ type: "error", title: apiErrorMessage(error, t) })
    },
    [t]
  )
}
