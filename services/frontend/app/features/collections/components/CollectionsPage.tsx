import { useTranslation } from "react-i18next"
import { Link, useNavigate } from "react-router"

import {
  useCollectionsCreate,
  useCollectionsList,
  useCollectionsQuota,
} from "~/api/gen/endpoints"
import type { CollectionView } from "~/api/gen/schemas"
import { NameForm } from "~/components/name-form"
import { QueryBoundary } from "~/components/query-boundary"
import { Badge } from "~/components/ui/badge"
import { Card, CardContent, CardHeader, CardTitle } from "~/components/ui/card"
import { Empty, EmptyDescription, EmptyHeader } from "~/components/ui/empty"
import {
  Item,
  ItemActions,
  ItemContent,
  ItemDescription,
  ItemGroup,
  ItemTitle,
} from "~/components/ui/item"
import { Progress } from "~/components/ui/progress"
import { useFormatters } from "~/hooks/use-formatters"
import { COLLECTION_TITLE_MAX_LENGTH } from "../lib/limits"

/** A full progress bar, in percent. */
const FULL_PERCENT = 100

function CollectionList({
  title,
  items,
}: {
  title: string
  items: CollectionView[]
}) {
  const { t } = useTranslation("collections")
  if (items.length === 0) return null
  return (
    <section className="flex flex-col gap-2">
      <h2 className="text-lg font-medium">{title}</h2>
      <ItemGroup className="gap-2">
        {items.map((collection) => (
          <Item
            key={collection.id}
            variant="outline"
            render={<Link to={`/collections/${collection.id}`} />}
          >
            <ItemContent>
              <ItemTitle>{collection.title}</ItemTitle>
              <ItemDescription>{collection.owner_name}</ItemDescription>
            </ItemContent>
            <ItemActions>
              {collection.is_system ? (
                <Badge variant="secondary">{t("list.system")}</Badge>
              ) : null}
              <Badge variant="outline">
                {t(`visibility.${collection.visibility}`)}
              </Badge>
            </ItemActions>
          </Item>
        ))}
      </ItemGroup>
    </section>
  )
}

function QuotaBar() {
  const { t } = useTranslation("collections")
  const quota = useCollectionsQuota()
  const { number: numbers } = useFormatters()
  if (quota.data === undefined) return null
  const { text_used, text_limit, collections_used, collections_limit } =
    quota.data
  return (
    <div className="flex flex-col gap-1 text-sm text-muted-foreground">
      <span>
        {t("list.quota", {
          used: numbers.format(text_used),
          limit: numbers.format(text_limit),
          count: collections_used,
          max: collections_limit,
        })}
      </span>
      <Progress
        aria-label={t("list.quota", {
          used: numbers.format(text_used),
          limit: numbers.format(text_limit),
          count: collections_used,
          max: collections_limit,
        })}
        value={
          text_limit === 0
            ? FULL_PERCENT
            : (FULL_PERCENT * text_used) / text_limit
        }
      />
    </div>
  )
}

/**
 * The collections index: a form to create a collection, the user's quota, and
 * every collection they can see grouped by owner. Creating one opens it.
 */
export function CollectionsPage() {
  const { t } = useTranslation("collections")
  const navigate = useNavigate()
  const groups = useCollectionsList()
  const create = useCollectionsCreate()

  return (
    <div className="mx-auto flex w-full max-w-3xl flex-col gap-6 p-4 md:p-8">
      <title>{t("list.title")}</title>
      <div className="flex flex-col gap-1">
        <h1 className="text-2xl font-semibold">{t("list.title")}</h1>
        <p className="text-sm text-muted-foreground">{t("list.description")}</p>
      </div>
      <Card>
        <CardHeader>
          <CardTitle>{t("list.create")}</CardTitle>
        </CardHeader>
        <CardContent className="flex flex-col gap-4">
          <NameForm
            id="collection-title"
            field="title"
            label={t("list.titleLabel")}
            submitLabel={t("list.create")}
            requiredMessage={t("list.titleRequired")}
            maxLength={COLLECTION_TITLE_MAX_LENGTH}
            onSubmit={async (title) => {
              const created = await create.mutateAsync({ data: { title } })
              await navigate(`/collections/${created.id}`)
            }}
          />
          <QuotaBar />
        </CardContent>
      </Card>
      <QueryBoundary query={groups}>
        {(data) => (
          <div className="flex flex-col gap-6">
            <CollectionList title={t("list.mine")} items={data.mine} />
            {data.organizations.map((group) => (
              <CollectionList
                key={group.organization_id}
                title={group.name}
                items={group.items}
              />
            ))}
            <CollectionList title={t("list.public")} items={data.public} />
            <CollectionList title={t("list.others")} items={data.others} />
            {data.mine.length +
              data.public.length +
              data.others.length +
              data.organizations.reduce(
                (total, group) => total + group.items.length,
                0
              ) ===
            0 ? (
              <Empty className="border">
                <EmptyHeader>
                  <EmptyDescription>{t("list.empty")}</EmptyDescription>
                </EmptyHeader>
              </Empty>
            ) : null}
          </div>
        )}
      </QueryBoundary>
    </div>
  )
}
