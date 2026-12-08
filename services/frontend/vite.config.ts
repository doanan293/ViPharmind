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

// No such mode: loadEnv then reads only `.env` and `.env.local`, never the root
// `.env.production`, which holds the production secrets that `sync_env.py` pushes to Vercel.
const ENV_MODE = "repository"

export default defineConfig(() => {
  const env = loadEnv(ENV_MODE, ENV_DIR, "")
  for (const name of APP_VARIABLES) {
    const value = env[name]
    if (value !== undefined) process.env[name] ??= value
  }
  return {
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
