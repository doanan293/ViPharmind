import { defineConfig, devices } from "@playwright/test"

// The demo walkthrough against the local demo stack (lab/pharma-lab/demo/demo_stack.sh up). Chapters run
// one by one while developing (`npm run demo -- -g <chapter>`); `npm run demo:video` records the
// whole walkthrough as one video in demo-videos/.
const video = process.env.DEMO_VIDEO === "1"

/** A recorded walkthrough may take up to an hour. */
const VIDEO_TIMEOUT_MS = 3_600_000
/** One demo chapter without recording. */
const DEMO_TIMEOUT_MS = 300_000

export default defineConfig({
  testDir: "./tests/demo",
  testMatch: video ? "walkthrough.demo.ts" : "**/*.demo.ts",
  outputDir: "./demo-videos",
  workers: 1,
  fullyParallel: false,
  retries: 0,
  timeout: video ? VIDEO_TIMEOUT_MS : DEMO_TIMEOUT_MS,
  expect: { timeout: 120_000 },
  reporter: [["list"]],
  use: {
    ...devices["Desktop Chrome"],
    baseURL: process.env.DEMO_URL ?? "http://localhost:8080",
    viewport: { width: 1440, height: 900 },
    locale: "vi-VN",
    video: video ? { mode: "on", size: { width: 1440, height: 900 } } : "off",
    screenshot: "only-on-failure",
    // A wrong selector fails fast; answers wait in `ask` with their own timeout.
    actionTimeout: 30_000,
    launchOptions: { slowMo: 60 },
  },
})
