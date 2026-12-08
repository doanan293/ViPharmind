import { reactRouter } from "@react-router/dev/vite"
import tailwindcss from "@tailwindcss/vite"
import { defineConfig, loadEnv } from "vite"

// The repository's single .env (see .env.example) sits two levels up.
const ENV_DIR = "../.."
// The only variables of it this app reads; the backend's secrets stay out of this process.
const APP_VARIABLES = [
  "API_INTERNAL_URL",
  "PUBLIC_SITE_URL",
  "API_PROXY_SECRET",
  "THEME_COOKIE_SECRET",
]

export default defineConfig(({ mode }) => {
  const env = loadEnv(mode, ENV_DIR, "")
  for (const name of APP_VARIABLES) {
    const value = env[name]
    if (value !== undefined) process.env[name] ??= value
  }
  return {
    envDir: ENV_DIR,
    resolve: { tsconfigPaths: true },
    plugins: [tailwindcss(), reactRouter()],
    server: {
      port: 3000,
      strictPort: true,
      // Same origin in development: the browser calls /api on :3000 and Vite forwards it.
      proxy: {
        "/api": {
          target: process.env.API_INTERNAL_URL ?? "http://127.0.0.1:8000",
        },
      },
    },
  }
})
