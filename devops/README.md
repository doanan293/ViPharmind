# DevOps

Compose files, Dockerfiles and deployment tooling. Runtime operations are scripts in `services/backend/scripts/`
(`uv run python scripts/<name>.py`; inside the image `python scripts/<name>.py`).

## Local stack

See the root `README.md` for the day-to-day flow (data services in Docker, backend and
frontend on the host) and for the whole stack in Docker.

## Production runbook

Architecture: frontend and backend on Vercel, data on Neon (Postgres) and Qdrant Cloud, models
through OpenRouter, mail through Resend. Everything is on a free plan except OpenRouter, which
needs credit.

### Infrastructure facts

- **Neon**: project in Singapore, database `neondb`, pooled DSN in the production env file.
- **Qdrant Cloud**: free cluster `vipharmind` on AWS US Oregon (the Free plan has no Asia
  region). A Free cluster pauses itself after a week without queries; the daily Vercel cron
  calling `/api/v1/health` keeps it running.
- **Vercel backend**: project `vipharmind-api` (FastAPI Function, region `sin1`, Large
  Functions, GitHub-connected), deploys on every push to `main`. Cold start about 10 s, then
  under 1 s. `PHARMA_API__TRUSTED_PROXY_HOPS=1` makes the real client IP survive both direct
  calls and calls through the frontend.
- **Vercel frontend**: project `vipharmind`, React Router preset, GitHub-connected. Env:
  `API_INTERNAL_URL`, `PUBLIC_SITE_URL`, `THEME_COOKIE_SECRET`, `API_PROXY_SECRET`
  (shared with the backend's `PHARMA_API__PROXY_SECRET`).
- **Google sign-in**: OAuth client `ViPharmind`; redirect URIs
  `https://vipharmind.vercel.app/auth/google/callback`, `…/auth/google/link-callback` and the
  two matching `http://localhost:3000` URIs. To change client, edit
  `PHARMA_AUTH__GOOGLE_CLIENT_ID` / `_SECRET` and run `uv run python devops/vercel/sync_env.py`.
- **Resend**: sends from `onboarding@resend.dev`, which only reaches the Resend account's own
  address. For other recipients verify `mail.<domain>` on Resend (SPF, DKIM, MX), set
  `PHARMA_EMAIL__SENDER=no-reply@mail.<domain>`, run `sync_env.py`. `*.vercel.app` cannot be used.
- **Maintenance cron**: Vercel calls `/api/v1/maintenance/daily` every day with
  `Authorization: Bearer <CRON_SECRET>`; set `CRON_SECRET` (e.g. `openssl rand -hex 32`) as a
  Production variable of `vipharmind-api` and redeploy, or the cron is rejected.
- **OpenRouter**: the only paid service; every production answer calls it, so check the balance
  regularly. Embedding model in production: `qwen/qwen3-embedding-8b` (4096 dimensions); a corpus
  must be imported with the embedding model the backend uses.

### Deploy the backend

Vercel builds the backend on every push to `main`. It does not run migrations: run them from
your machine before pushing a change that has one.

```bash
cd services/backend
uv run python scripts/migrate.py --env-file ../../.env.production
```

Environment changes: edit `.env.production`, then from the repo root run
`uv run python devops/vercel/sync_env.py` (pushes the `PHARMA_*` variables that `settings.yaml` does not own to `vipharmind-api` and
redeploys; `--target frontend` pushes the four frontend variables). Never `vercel deploy` from a machine: the CLI uploads `.env` files.

### First data load (from your machine)

The production database starts empty.

```bash
cd services/backend
uv run python scripts/corpus.py --env-file ../../.env.production import ../../lab/pharma-lab/data/corpus/formulary --collection formulary --publish
uv run python scripts/check.py --env-file ../../.env.production
```

Runbook for the import:

1. Embed the bundle with the production model first, on your machine:
   `uv run pharma-lab bundle embed --bundle <bundle> --backend openrouter --model qwen/qwen3-embedding-8b --dimension 4096`
   (from `lab/pharma-lab`; it prints how many texts are not cached before it calls OpenRouter).
2. Run the import above. It reads the vectors from the bundle and prints
   `Embed N chunks (~T tokens) with <model>? [y/N]` for the chunks that have none; answer `y`, or
   pass `--yes` in a script. With the vectors in the bundle, `N` is 0 and nothing is embedded.
3. A bundle with chunks but without vectors for the production model is embedded through the
   endpoint at import time, at OpenRouter's price.

### After a release

- `curl https://vipharmind.vercel.app/api/v1/health` returns `"status": "ok"`.
- Register by email, receive the code, ask one question, open citation `[1]`.
- Grant yourself admin: `uv run python scripts/superadmin.py --env-file ../../.env.production grant <email>`.
- Create a collection, add a document, publish: the job runs inside the publish request (up to
  300 s) and ends at "Đã xuất bản bản 1.".
- Settings → Sessions shows your real `ip_address`; the Vercel IP means `API_PROXY_SECRET` and
  `PHARMA_API__PROXY_SECRET` differ, or `TRUSTED_PROXY_HOPS` needs measuring again.

### When to scale

| Component | First limit | Next step |
| --- | --- | --- |
| Vercel Hobby | non-commercial; 300 s functions, 4 h CPU a month | Vercel Pro |
| Neon | 0.5 GB | Launch plan, 10 GB |
| Qdrant Cloud | 1 GB, fills before Neon | paid cluster |
| OpenRouter | prepaid credit | pay per token |
| Resend Free | 3,000 mails a month, 100 a day | Pro plan |
