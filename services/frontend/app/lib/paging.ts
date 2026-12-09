/** The part of a cursor-paged response that tells where the next page starts. */
export type CursorPage = { next_cursor?: string | null | undefined }

/**
 * Query options for an infinite list over a cursor-paged endpoint: the first page has no
 * cursor, and each page names the cursor of the next one until `next_cursor` is empty.
 * Spread it into the `query` options of a generated `…Infinite` hook.
 */
export const cursorPaging = {
  initialPageParam: undefined,
  getNextPageParam: (page: CursorPage) => page.next_cursor ?? undefined,
}

/** The items of every loaded page in order; empty until the first page has loaded. */
export function flattenPages<Item>(
  pages: readonly { items: readonly Item[] }[] | undefined
): Item[] {
  return pages?.flatMap((page) => page.items) ?? []
}
