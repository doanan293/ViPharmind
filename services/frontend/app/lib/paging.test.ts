import { describe, expect, test } from "vitest"

import { cursorPaging, flattenPages } from "./paging"

describe("cursorPaging", () => {
  test("starts without a cursor and follows next_cursor", () => {
    expect(cursorPaging.initialPageParam).toBeUndefined()
    expect(cursorPaging.getNextPageParam({ next_cursor: "abc" })).toBe("abc")
  })

  test("stops when the last page has no next_cursor", () => {
    expect(cursorPaging.getNextPageParam({ next_cursor: null })).toBeUndefined()
    expect(cursorPaging.getNextPageParam({})).toBeUndefined()
  })
})

describe("flattenPages", () => {
  test("joins the items of every page in order", () => {
    expect(flattenPages([{ items: [1, 2] }, { items: [3] }])).toEqual([1, 2, 3])
  })

  test("is empty before the first page loads", () => {
    expect(flattenPages(undefined)).toEqual([])
  })
})
