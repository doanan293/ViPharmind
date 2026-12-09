import { HttpResponse, http } from "msw"
import { afterEach, describe, expect, test } from "vitest"

import { getUsersCurrentUserMockHandler } from "~/api/gen/endpoints.msw"
import { getQueryClient } from "~/api/query-client"
import { requireUser } from "~/features/auth/lib/require-user"
import { worker } from "../../../../tests/msw/browser"
import { accountView } from "../../../../tests/utils/account"

/** React Router's `redirect()` answers with 302 Found. */
const HTTP_FOUND = 302

describe("requireUser", () => {
  afterEach(() => {
    getQueryClient().clear()
  })

  test("returns the signed-in user", async () => {
    const user = accountView({ id: "u1" })
    worker.use(getUsersCurrentUserMockHandler(user))

    await expect(
      requireUser(new Request("http://localhost/chat"))
    ).resolves.toEqual(user)
  })

  test("throws a redirect to /login with the requested path on 401", async () => {
    worker.use(
      http.get("/api/v1/users/me", () =>
        HttpResponse.json(
          {
            type: "urn:pharma-agent:problem:unauthorized",
            title: "Unauthorized",
            status: 401,
            code: "UNAUTHORIZED",
          },
          {
            status: 401,
            headers: { "Content-Type": "application/problem+json" },
          }
        )
      )
    )

    const thrown = await requireUser(
      new Request("http://localhost/chat/7f0c?draft=1")
    ).catch((caught: unknown) => caught)

    expect(thrown).toBeInstanceOf(Response)
    expect(
      thrown instanceof Response
        ? [thrown.status, thrown.headers.get("Location")]
        : []
    ).toEqual([HTTP_FOUND, "/login?next=%2Fchat%2F7f0c%3Fdraft%3D1"])
  })

  test("redirects when the cached session has gone stale and expired", async () => {
    worker.use(getUsersCurrentUserMockHandler(accountView({ id: "u1" })))
    await requireUser(new Request("http://localhost/chat"))
    await getQueryClient().invalidateQueries()
    worker.use(
      http.get("/api/v1/users/me", () =>
        HttpResponse.json(
          {
            type: "urn:pharma-agent:problem:unauthorized",
            title: "Unauthorized",
            status: 401,
            code: "UNAUTHORIZED",
          },
          {
            status: 401,
            headers: { "Content-Type": "application/problem+json" },
          }
        )
      )
    )

    const thrown = await requireUser(
      new Request("http://localhost/chat")
    ).catch((caught: unknown) => caught)

    expect(thrown).toBeInstanceOf(Response)
  })
})
