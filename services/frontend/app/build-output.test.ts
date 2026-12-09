import { execFileSync } from "node:child_process"
import { readdirSync, readFileSync } from "node:fs"
import { join } from "node:path"
import { beforeAll, describe, expect, test } from "vitest"

const ASSETS = join(process.cwd(), "build", "client", "assets")
const BUILD_TIMEOUT_MS = 240_000

function assets(extension: string): { name: string; text: string }[] {
  return readdirSync(ASSETS)
    .filter((name) => name.endsWith(extension))
    .map((name) => ({ name, text: readFileSync(join(ASSETS, name), "utf8") }))
}

describe("production build", () => {
  beforeAll(() => {
    // The build runs as production does: NODE_ENV unset (vite then builds for production) and a
    // theme secret, which the server bundle needs when it prerenders.
    const { NODE_ENV: _ignored, ...environment } = process.env
    execFileSync("npx", ["react-router", "build"], {
      stdio: "ignore",
      env: { ...environment, THEME_COOKIE_SECRET: "build-test" },
    })
  }, BUILD_TIMEOUT_MS)

  test("KaTeX styles ship with the chat only, not with every page", () => {
    const withKatex = assets(".css").filter(({ text }) =>
      text.includes("katex")
    )
    expect(withKatex.length).toBeGreaterThan(0)
    const global = assets(".css").filter(({ name }) => name.startsWith("app-"))
    expect(global.length).toBeGreaterThan(0)
    for (const { text } of global) {
      expect(text).not.toContain("katex")
    }
  })

  test("each language is its own chunk, so a page loads one", () => {
    const js = assets(".js")
    const vietnamese = js.filter(({ text }) =>
      text.includes("Đăng nhập để tra cứu thông tin thuốc")
    )
    const english = js.filter(({ text }) =>
      text.includes("Sign in to look up drug information.")
    )
    expect(vietnamese.length).toBeGreaterThan(0)
    expect(english.length).toBeGreaterThan(0)
    for (const { name } of vietnamese) {
      expect(english.map((chunk) => chunk.name)).not.toContain(name)
    }
  })
})
