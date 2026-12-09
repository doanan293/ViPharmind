import type {
  InfiniteData,
  UseInfiniteQueryResult,
} from "@tanstack/react-query"
import { useTranslation } from "react-i18next"

import type { AuditPage, Problem } from "~/api/gen/schemas"
import { QueryBoundary } from "~/components/query-boundary"
import { Button } from "~/components/ui/button"
import { Empty, EmptyDescription, EmptyHeader } from "~/components/ui/empty"

import { describeEvent } from "../lib/describe-event"

/** An infinite audit-log query, as every audit endpoint's generated hook returns it. */
export type AuditQuery = UseInfiniteQueryResult<
  InfiniteData<AuditPage, string | null | undefined>,
  Problem
>

/** Any audit log: an organization's, the user's own, or the whole system's. */
export function AuditList({ query }: { query: AuditQuery }) {
  const { t, i18n } = useTranslation("audit")
  const format = new Intl.DateTimeFormat(i18n.language, {
    dateStyle: "medium",
    timeStyle: "short",
  })
  return (
    <QueryBoundary query={query}>
      {(data) => {
        const events = data.pages.flatMap((page) => page.items)
        if (events.length === 0) {
          return (
            <Empty className="border">
              <EmptyHeader>
                <EmptyDescription>{t("page.empty")}</EmptyDescription>
              </EmptyHeader>
            </Empty>
          )
        }
        return (
          <div className="flex flex-col gap-3">
            <ol className="flex flex-col gap-2">
              {events.map((event) => (
                <li key={event.id} className="flex flex-col text-sm">
                  <span>{describeEvent(event, t)}</span>
                  <time
                    dateTime={event.occurred_at}
                    className="text-xs text-muted-foreground"
                  >
                    {format.format(new Date(event.occurred_at))}
                  </time>
                </li>
              ))}
            </ol>
            {query.hasNextPage ? (
              <Button
                type="button"
                variant="outline"
                className="self-start"
                disabled={query.isFetchingNextPage}
                onClick={() => void query.fetchNextPage()}
              >
                {t("page.loadMore")}
              </Button>
            ) : null}
          </div>
        )
      }}
    </QueryBoundary>
  )
}
