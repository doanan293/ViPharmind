import type { ReactNode } from "react"
import { useTranslation } from "react-i18next"

import { Alert, AlertAction, AlertDescription } from "~/components/ui/alert"
import { Button } from "~/components/ui/button"
import { Spinner } from "~/components/ui/spinner"
import { apiErrorMessage } from "~/i18n/error-message"

/** The part of a TanStack query result (plain or infinite) that `QueryBoundary` reads. */
export type BoundaryQuery<TData> = {
  data: TData | undefined
  isError: boolean
  error: unknown
  refetch: () => unknown
}

/**
 * Shows what a query is doing: a spinner while nothing has loaded, an alert with the
 * translated error and a retry button when the first load failed, and `children(data)`
 * otherwise. Data that is already loaded stays on screen if a later refresh fails.
 */
export function QueryBoundary<TData>({
  query,
  children,
}: {
  query: BoundaryQuery<TData>
  children: (data: TData) => ReactNode
}) {
  const { t } = useTranslation("common")
  const { t: tErrors } = useTranslation("errors")

  if (query.data !== undefined) {
    return children(query.data)
  }
  if (query.isError) {
    return (
      <Alert variant="destructive">
        <AlertDescription>
          {apiErrorMessage(query.error, tErrors)}
        </AlertDescription>
        <AlertAction>
          <Button
            variant="outline"
            size="sm"
            onClick={() => void query.refetch()}
          >
            {t("actions.retry")}
          </Button>
        </AlertAction>
      </Alert>
    )
  }
  return <Spinner />
}
