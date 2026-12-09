import { type MiddlewareFunction, RouterContextProvider } from "react-router"
import { describe, expect, test, vi } from "vitest"

import { exceptApiRequests } from "./skip-api.server"

function run(path: string) {
  const inner = vi.fn<MiddlewareFunction<unknown>>(() => Promise.resolve())
  const next = vi.fn(() => Promise.resolve())
  const args: Parameters<MiddlewareFunction<unknown>>[0] = {
    request: new Request(`http://localhost${path}`),
    url: new URL(`http://localhost${path}`),
    pattern: path,
    params: {},
    context: new RouterContextProvider(),
  }
  return Promise.resolve(exceptApiRequests(inner)(args, next)).then(() => ({
    inner,
    next,
  }))
}

describe("exceptApiRequests", () => {
  test("/api requests skip the wrapped middleware", async () => {
    const { inner, next } = await run("/api/v1/conversations")
    expect(inner).not.toHaveBeenCalled()
    expect(next).toHaveBeenCalledOnce()
  })

  test("page requests still run the wrapped middleware", async () => {
    const { inner } = await run("/app/chat")
    expect(inner).toHaveBeenCalledOnce()
  })
})
