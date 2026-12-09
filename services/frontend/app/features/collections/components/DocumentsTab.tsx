import { useQueryClient } from "@tanstack/react-query"
import { useTranslation } from "react-i18next"
import { Link } from "react-router"

import {
  getDocumentsListQueryKey,
  useDocumentsDelete,
  useDocumentsList,
} from "~/api/gen/endpoints"
import { QueryBoundary } from "~/components/query-boundary"
import { Button, buttonVariants } from "~/components/ui/button"
import { Empty, EmptyDescription, EmptyHeader } from "~/components/ui/empty"
import {
  Table,
  TableBody,
  TableCell,
  TableHead,
  TableHeader,
  TableRow,
} from "~/components/ui/table"
import { useErrorToast } from "~/hooks/use-error-toast"
import { useFormatters } from "~/hooks/use-formatters"

/**
 * The collection's documents as a table with size and last change. Editors
 * also get links to add and edit documents and a delete button per row.
 */
export function DocumentsTab({
  collectionId,
  editable,
}: {
  collectionId: string
  editable: boolean
}) {
  const { t } = useTranslation("collections")
  const showError = useErrorToast()
  const queryClient = useQueryClient()
  const documents = useDocumentsList(collectionId)
  const remove = useDocumentsDelete()
  const { number: numbers, date: dates } = useFormatters()

  return (
    <QueryBoundary query={documents}>
      {(data) => {
        return (
          <div className="flex flex-col gap-4">
            {editable ? (
              <Link
                to={`/collections/${collectionId}/documents/new`}
                className={buttonVariants({ className: "self-start" })}
              >
                {t("documents.add")}
              </Link>
            ) : null}
            {data.length === 0 ? (
              <Empty className="border">
                <EmptyHeader>
                  <EmptyDescription>{t("documents.empty")}</EmptyDescription>
                </EmptyHeader>
              </Empty>
            ) : (
              <Table>
                <TableHeader>
                  <TableRow>
                    <TableHead>{t("documents.title")}</TableHead>
                    <TableHead>{t("editor.kind")}</TableHead>
                    <TableHead className="text-right">
                      {t("documents.chars")}
                    </TableHead>
                    <TableHead>{t("documents.updated")}</TableHead>
                    {editable ? <TableHead /> : null}
                  </TableRow>
                </TableHeader>
                <TableBody>
                  {data.map((document) => (
                    <TableRow key={document.id}>
                      <TableCell>
                        {editable ? (
                          <Link
                            to={`/collections/${collectionId}/documents/${document.id}`}
                            className="underline-offset-4 hover:underline"
                          >
                            {document.title}
                          </Link>
                        ) : (
                          document.title
                        )}
                      </TableCell>
                      <TableCell>
                        {t(`editor.kindValue.${document.kind}`)}
                      </TableCell>
                      <TableCell className="text-right">
                        {numbers.format(document.char_count)}
                      </TableCell>
                      <TableCell>
                        {dates.format(new Date(document.updated_at))}
                      </TableCell>
                      {editable ? (
                        <TableCell>
                          <Button
                            variant="ghost"
                            size="sm"
                            aria-label={t("documents.delete", {
                              title: document.title,
                            })}
                            disabled={remove.isPending}
                            onClick={() =>
                              remove.mutate(
                                { collectionId, documentId: document.id },
                                {
                                  onSuccess: () =>
                                    void queryClient.invalidateQueries({
                                      queryKey:
                                        getDocumentsListQueryKey(collectionId),
                                    }),
                                  onError: (error) => showError(error),
                                }
                              )
                            }
                          >
                            {t("actions.deleteConfirm")}
                          </Button>
                        </TableCell>
                      ) : null}
                    </TableRow>
                  ))}
                </TableBody>
              </Table>
            )}
          </div>
        )
      }}
    </QueryBoundary>
  )
}
