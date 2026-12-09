import { useTranslation } from "react-i18next"

import {
  useAdminCollectionsList,
  useAdminIngestJobsList,
} from "~/api/gen/endpoints"
import { QueryBoundary } from "~/components/query-boundary"
import { useFormatters } from "~/hooks/use-formatters"
import { RECENT_JOBS } from "./JobsSection"
import { SectionCards } from "./section-cards"

/** The section cards of the dashboard, filled from the admin endpoints. */
export function AdminOverview() {
  const { t } = useTranslation("admin", { keyPrefix: "overview" })
  const { number: numbers } = useFormatters()
  const collectionsQuery = useAdminCollectionsList()
  const jobsQuery = useAdminIngestJobsList({ limit: RECENT_JOBS })
  const collections = collectionsQuery.data
  const jobs = jobsQuery.data
  const failed = collectionsQuery.isError ? collectionsQuery : jobsQuery
  const total = (pick: (documents: number, points: number) => number) =>
    collections === undefined
      ? null
      : numbers.format(
          collections.reduce(
            (sum, item) => sum + pick(item.documents, item.qdrant_points),
            0
          )
        )
  if (failed.isError && (collections === undefined || jobs === undefined)) {
    return (
      <QueryBoundary
        query={{
          data: undefined,
          isError: true,
          error: failed.error,
          refetch: () =>
            Promise.all([collectionsQuery.refetch(), jobsQuery.refetch()]),
        }}
      >
        {() => null}
      </QueryBoundary>
    )
  }
  return (
    <SectionCards
      cards={[
        {
          label: t("collections"),
          value:
            collections === undefined
              ? null
              : numbers.format(collections.length),
          hint: t("collectionsHint", {
            count:
              collections?.filter(
                (item) => item.collection.current_release_number !== null
              ).length ?? 0,
          }),
        },
        {
          label: t("documents"),
          value: total((documents) => documents),
          hint: t("documentsHint"),
        },
        {
          label: t("points"),
          value: total((_documents, points) => points),
          hint: t("pointsHint"),
        },
        {
          label: t("failedJobs"),
          value:
            jobs === undefined
              ? null
              : numbers.format(
                  jobs.filter((job) => job.status === "failed").length
                ),
          hint: t("failedJobsHint", { count: RECENT_JOBS }),
        },
      ]}
    />
  )
}
