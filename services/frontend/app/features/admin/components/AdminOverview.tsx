import { useTranslation } from "react-i18next"

import {
  useAdminCollectionsList,
  useAdminIngestJobsList,
} from "~/api/gen/endpoints"
import { QueryBoundary } from "~/components/query-boundary"
import { SectionCards } from "~/components/section-cards"

import { RECENT_JOBS } from "./JobsSection"

/** The section cards of the dashboard, filled from the admin endpoints. */
export function AdminOverview() {
  const { t, i18n } = useTranslation("admin", { keyPrefix: "overview" })
  const numbers = new Intl.NumberFormat(i18n.language)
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
          refetch: failed.refetch,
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
