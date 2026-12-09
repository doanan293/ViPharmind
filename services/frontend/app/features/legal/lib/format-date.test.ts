import { afterEach, describe, expect, test } from "vitest"

import { formatLegalDate } from "./format-date"

const ORIGINAL_TZ = process.env.TZ

afterEach(() => {
  if (ORIGINAL_TZ === undefined) {
    delete process.env.TZ
  } else {
    process.env.TZ = ORIGINAL_TZ
  }
})

describe("formatLegalDate", () => {
  test("shows the same day in every time zone", () => {
    process.env.TZ = "UTC"
    const utc = formatLegalDate("2026-01-01", "en")
    process.env.TZ = "America/Los_Angeles"
    const losAngeles = formatLegalDate("2026-01-01", "en")

    expect(losAngeles).toBe(utc)
    expect(utc).toBe("January 1, 2026")
  })

  test("formats in the page language", () => {
    expect(formatLegalDate("2026-01-01", "vi")).toContain("2026")
  })
})
