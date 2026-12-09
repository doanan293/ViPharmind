import { useQueryClient } from "@tanstack/react-query"
import { useTranslation } from "react-i18next"

import {
  getCollectionsColloquialGetQueryKey,
  useCollectionsColloquialGet,
  useCollectionsColloquialPut,
  useCollectionsSections,
} from "~/api/gen/endpoints"
import type { ColloquialMappingRecord, SectionChoice } from "~/api/gen/schemas"
import { QueryBoundary } from "~/components/query-boundary"
import { TagsInput } from "~/components/tags-input"
import { Button } from "~/components/ui/button"
import { Input } from "~/components/ui/input"
import { toast } from "~/components/ui/toast"
import { useErrorToast } from "~/hooks/use-error-toast"
import { type EditableRow, useEditableRows } from "../hooks/use-editable-rows"
import { EmptyRows, RowListActions } from "./RowListActions"
import { SectionPicker } from "./SectionPicker"

interface Fields {
  key: string
  aliases: string[]
  visualSign: string
  products: string[]
  sections: string[]
}

const TEXT_FIELDS = ["key", "visualSign"] as const
const LIST_FIELDS = ["aliases", "products"] as const

type Row = EditableRow<Fields>

const BLANK_RECORD: ColloquialMappingRecord = { key: "" }

function toFields(record: ColloquialMappingRecord): Fields {
  return {
    key: record.key,
    aliases: [...(record.aliases ?? [])],
    visualSign: record.visual_sign ?? "",
    products: [...(record.product_names ?? [])],
    sections: [...(record.section_keys ?? [])],
  }
}

function toRecord(row: Row): ColloquialMappingRecord {
  return {
    key: row.key.trim(),
    aliases: row.aliases,
    visual_sign: row.visualSign.trim(),
    product_names: row.products,
    section_keys: row.sections,
  }
}

type Labels = Record<
  (typeof TEXT_FIELDS)[number] | (typeof LIST_FIELDS)[number],
  string
>

function ColloquialRow({
  row,
  choices,
  labels,
  editable,
  handlers,
}: {
  row: Row
  choices: SectionChoice[]
  labels: Labels
  editable: boolean
  handlers: { onChange: (patch: Partial<Row>) => void; onRemove: () => void }
}) {
  const { t } = useTranslation("collections")
  const { onChange, onRemove } = handlers
  return (
    <li className="grid gap-2 rounded-lg border p-3 sm:grid-cols-4">
      {TEXT_FIELDS.map((field) => (
        <Input
          key={field}
          aria-label={labels[field]}
          placeholder={labels[field]}
          value={row[field]}
          readOnly={!editable}
          onChange={(event) => onChange({ [field]: event.target.value })}
        />
      ))}
      {LIST_FIELDS.map((field) => (
        <TagsInput
          key={field}
          label={labels[field]}
          placeholder={labels[field]}
          value={row[field]}
          disabled={!editable}
          onValueChange={(value) => onChange({ [field]: value })}
        />
      ))}
      <div className="flex items-start gap-2 sm:col-span-4">
        <div className="flex-1">
          <SectionPicker
            choices={choices}
            value={row.sections}
            label={t("colloquial.sections")}
            empty={t("colloquial.noSections")}
            disabled={!editable}
            onValueChange={(sections) => onChange({ sections })}
          />
        </div>
        {editable ? (
          <Button variant="ghost" size="sm" onClick={onRemove}>
            {t("colloquial.remove")}
          </Button>
        ) : null}
      </div>
    </li>
  )
}

function ColloquialEditor({
  collectionId,
  records,
  choices,
  editable,
}: {
  collectionId: string
  records: ColloquialMappingRecord[]
  choices: SectionChoice[]
  editable: boolean
}) {
  const { t } = useTranslation("collections")
  const showError = useErrorToast()
  const queryClient = useQueryClient()
  const save = useCollectionsColloquialPut()
  const { rows, change, remove, add } = useEditableRows(
    records,
    toFields,
    BLANK_RECORD
  )
  const labels: Labels = {
    key: t("colloquial.key"),
    aliases: t("colloquial.aliases"),
    visualSign: t("colloquial.visualSign"),
    products: t("colloquial.products"),
  }

  function saveAll() {
    save.mutate(
      {
        collectionId,
        data: rows.filter((row) => row.key.trim() !== "").map(toRecord),
      },
      {
        onSuccess: (saved) => {
          queryClient.setQueryData(
            getCollectionsColloquialGetQueryKey(collectionId),
            saved
          )
          toast.add({ type: "success", title: t("colloquial.saved") })
        },
        onError: (error) => showError(error),
      }
    )
  }

  return (
    <div className="flex flex-col gap-4">
      {rows.length === 0 ? <EmptyRows text={t("colloquial.empty")} /> : null}
      <ul className="flex flex-col gap-3">
        {rows.map((row) => (
          <ColloquialRow
            key={row.rowId}
            row={row}
            choices={choices}
            labels={labels}
            editable={editable}
            handlers={{
              onChange: (patch) => change(row.rowId, patch),
              onRemove: () => remove(row.rowId),
            }}
          />
        ))}
      </ul>
      {editable ? (
        <RowListActions
          addLabel={t("colloquial.add")}
          saveLabel={t("colloquial.save")}
          saving={save.isPending}
          onAdd={add}
          onSave={saveAll}
        />
      ) : null}
    </div>
  )
}

/** Colloquial names point to sections of this collection's documents. */
export function ColloquialTab({
  collectionId,
  editable,
}: {
  collectionId: string
  editable: boolean
}) {
  const records = useCollectionsColloquialGet(collectionId)
  const sections = useCollectionsSections(collectionId)
  return (
    <QueryBoundary query={records}>
      {(recordData) => (
        <QueryBoundary query={sections}>
          {(choices) => (
            <ColloquialEditor
              collectionId={collectionId}
              records={recordData}
              choices={choices}
              editable={editable}
            />
          )}
        </QueryBoundary>
      )}
    </QueryBoundary>
  )
}
