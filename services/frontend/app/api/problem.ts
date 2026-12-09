import { z } from "zod"

const problemItemSchema = z.object({
  loc: z.array(z.union([z.string(), z.number()])),
  message: z.string(),
  type: z.string(),
})

/** One field-level validation error from a problem+json `errors` list (`loc` is the path to the field). */
export type ProblemItem = z.infer<typeof problemItemSchema>

const problemSchema = z.object({
  title: z.string().optional(),
  detail: z.string().nullish(),
  code: z.string(),
  errors: z.array(problemItemSchema).nullish(),
})

/** Bodies such as {"detail": "LOGIN_BAD_CREDENTIALS"} or {"detail": "Not Found"}. */
const detailSchema = z.object({ detail: z.string() })

const ERROR_CODE_PATTERN = /^[A-Z][A-Z0-9_]*$/

/** The code an `ApiError` carries when the response body names no machine-readable code. */
export const UNKNOWN_ERROR_CODE = "UNKNOWN"

/**
 * A failed backend response, normalised from problem+json, a bare `{"detail"}` body or no body.
 * Callers branch on `code` and `status`; `title` is the `message` and is not shown to users.
 */
export class ApiError extends Error {
  override readonly name = "ApiError"
  readonly status: number
  readonly code: string
  readonly detail: string | undefined
  readonly errors: ProblemItem[]
  /** Seconds to wait before retrying, from the Retry-After header of a 429. */
  readonly retryAfter: number | undefined

  constructor(init: {
    status: number
    code: string
    title: string
    detail?: string | undefined
    errors?: ProblemItem[]
    retryAfter?: number | undefined
  }) {
    super(init.title)
    this.status = init.status
    this.code = init.code
    this.detail = init.detail
    this.errors = init.errors ?? []
    this.retryAfter = init.retryAfter
  }
}

/** Type guard that narrows an unknown thrown value (e.g. a query error) to `ApiError`. */
export function isApiError(value: unknown): value is ApiError {
  return value instanceof ApiError
}

async function readJson(response: Response): Promise<unknown> {
  try {
    return await response.json()
  } catch {
    return undefined
  }
}

/** Reads the body of a non-OK response into an `ApiError`; never throws, even on a non-JSON body. */
export async function toApiError(response: Response): Promise<ApiError> {
  const status = response.status
  const fallbackTitle = response.statusText || `HTTP ${status}`
  const body = await readJson(response)
  const retryHeader = Number(response.headers.get("Retry-After"))
  const retryAfter =
    Number.isFinite(retryHeader) && retryHeader > 0 ? retryHeader : undefined

  const problem = problemSchema.safeParse(body)
  if (problem.success) {
    return new ApiError({
      status,
      code: problem.data.code,
      title: problem.data.title ?? fallbackTitle,
      detail: problem.data.detail ?? undefined,
      errors: problem.data.errors ?? [],
      retryAfter,
    })
  }

  const detail = detailSchema.safeParse(body)
  if (detail.success) {
    return new ApiError({
      status,
      code: ERROR_CODE_PATTERN.test(detail.data.detail)
        ? detail.data.detail
        : UNKNOWN_ERROR_CODE,
      title: fallbackTitle,
      detail: detail.data.detail,
      retryAfter,
    })
  }

  return new ApiError({
    status,
    code: UNKNOWN_ERROR_CODE,
    title: fallbackTitle,
    retryAfter,
  })
}

/**
 * Seconds the server asked the client to wait (a 429 with `Retry-After`), or `undefined`
 * when `error` is not a rate-limit answer.
 */
export function retryAfterOf(error: unknown): number | undefined {
  return isApiError(error) ? error.retryAfter : undefined
}
