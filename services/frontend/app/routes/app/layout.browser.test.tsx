import { RouterContextProvider } from "react-router"
import { afterEach, describe, expect, test } from "vitest"

import { getUsersCurrentUserMockHandler } from "~/api/gen/endpoints.msw"
import { getQueryClient } from "~/api/query-client"
import { worker } from "../../../tests/msw/browser"
import { accountView } from "../../../tests/utils/account"

import { clientLoader, clientMiddleware } from "./layout"

describe("private layout", () => {
  afterEach(() => {
    getQueryClient().clear()
  })

  test("checks the session once per navigation and hands the user to the loader", async () => {
    let requests = 0
    worker.use(
      getUsersCurrentUserMockHandler(() => {
        requests += 1
        return accountView({ id: "u1" })
      })
    )
    const context = new RouterContextProvider()
    const request = new Request("http://localhost/chat")
    const [middleware] = clientMiddleware
    await Promise.resolve(
      middleware?.({ request, context, params: {} } as never, async () => ({}))
    )
    await getQueryClient().invalidateQueries()

    const data = await clientLoader({
      request,
      context,
      params: {},
    } as never)

    expect(data.user.id).toBe("u1")
    expect(requests).toBe(1)
  })
})
