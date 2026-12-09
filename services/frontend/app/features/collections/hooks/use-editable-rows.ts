import { useRef, useState } from "react"

/** A row being edited: the caller's fields plus an id that stays put while rows move. */
export type EditableRow<Fields> = Fields & { rowId: number }

/** What `useEditableRows` returns. */
export type EditableRows<Fields> = {
  rows: EditableRow<Fields>[]
  /** Applies `patch` to the row with this id. */
  change: (rowId: number, patch: Partial<Fields>) => void
  /** Drops the row with this id. */
  remove: (rowId: number) => void
  /** Appends an empty row. */
  add: () => void
}

/**
 * The state of a list edited as a whole (the glossary, colloquial names): one row per
 * source record, with ids that keep React keys stable while rows are changed or removed.
 *
 * @param records the saved records the list starts from
 * @param toRow turns a saved record into an editable row
 * @param blank the record a newly added row starts from
 */
export function useEditableRows<Fields, Record>(
  records: readonly Record[],
  toRow: (record: Record) => Fields,
  blank: Record
): EditableRows<Fields> {
  const lastId = useRef(0)
  const withId = (record: Record): EditableRow<Fields> => {
    lastId.current += 1
    return { ...toRow(record), rowId: lastId.current }
  }
  const [rows, setRows] = useState(() => records.map(withId))
  return {
    rows,
    change: (rowId, patch) =>
      setRows((current) =>
        current.map((row) => (row.rowId === rowId ? { ...row, ...patch } : row))
      ),
    remove: (rowId) =>
      setRows((current) => current.filter((row) => row.rowId !== rowId)),
    add: () => setRows((current) => [...current, withId(blank)]),
  }
}
