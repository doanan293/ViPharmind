import { describe, expect, test } from "vitest"
import { renderHook } from "vitest-browser-react"

import { useEditableRows } from "./use-editable-rows"

type Saved = { name: string }

function setup(records: Saved[] = [{ name: "a" }, { name: "b" }]) {
  return renderHook(() =>
    useEditableRows(records, (record: Saved) => ({ name: record.name }), {
      name: "",
    })
  )
}

describe("useEditableRows", () => {
  test("starts with one row per saved record and distinct ids", async () => {
    const { result } = await setup()

    expect(result.current.rows.map((row) => row.name)).toEqual(["a", "b"])
    const ids = result.current.rows.map((row) => row.rowId)
    expect(new Set(ids).size).toBe(2)
  })

  test("changes only the row with the given id", async () => {
    const { result, act } = await setup()
    const id = result.current.rows[0]?.rowId ?? -1

    await act(() => result.current.change(id, { name: "changed" }))

    expect(result.current.rows.map((row) => row.name)).toEqual(["changed", "b"])
  })

  test("removing a row keeps the ids of the others", async () => {
    const { result, act } = await setup()
    const [first, second] = result.current.rows

    await act(() => result.current.remove(first?.rowId ?? -1))

    expect(result.current.rows).toEqual([second])
  })

  test("adds a blank row with a new id", async () => {
    const { result, act } = await setup([])

    await act(() => result.current.add())
    await act(() => result.current.add())

    const rows = result.current.rows
    expect(rows.map((row) => row.name)).toEqual(["", ""])
    expect(rows[0]?.rowId).not.toBe(rows[1]?.rowId)
  })
})
