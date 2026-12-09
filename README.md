# ViPharmind: trợ lý AI tra cứu thuốc cho người Việt

| Thư mục | Nội dung |
| --- | --- |
| `lab/pharma-lab/` | Công cụ offline: nguồn nội bộ (Dược thư Quốc gia, tờ hướng dẫn sử dụng thuốc) → knowledge bundle, embedding trên Kaggle, đánh giá retrieval |
| `services/backend/` | Backend AI agent (LangGraph, OpenAI SDK, Qdrant) |
| `services/frontend/` | Web app (React Router, SSR) |
| `devops/` | Compose (`devops/compose/`), Dockerfile (`devops/docker/`), cấu hình cho image bên thứ ba (nginx, CLIProxyAPI), `fetch-models.sh` và `devops/vercel/sync_env.py` đẩy biến môi trường production lên Vercel |
| `devops/compose/compose.yaml` | Stack local: Postgres, Qdrant, backend, frontend, nginx. Model gọi OpenRouter theo `.env` ở root |
| `devops/compose/compose.local-models.yaml` | Override: embedding và reranker llama.cpp chạy CPU trên máy |
| `devops/compose/compose.llm-proxy.yaml` | Override: các vai trò LLM gọi qua gateway CLIProxyAPI (Gemini, Claude, ...) |

## Chạy local

Chạy từ repo root. Mọi biến của compose và các script (port, Postgres, thư mục GGUF và dữ liệu, file
model, số luồng CPU) có giá trị mặc định ngay trong file compose hoặc script; `.env.example` ở root liệt
kê đủ các biến cùng giá trị mặc định. Muốn ghi đè thì chép thành `.env` ở root rồi sửa (docker compose
và `lab/pharma-lab/demo/demo_stack.sh` đều đọc), hoặc đặt biến shell cho một lệnh, ví dụ
`WEB_PORT=8081 docker compose --project-directory . -f devops/compose/compose.yaml up -d`. Secret và nhà cung cấp model nằm trong một file `.env` ở root
(chép từ `.env.example`: backend, frontend, lab và compose cùng đọc file này). Giá trị giống nhau ở mọi môi trường
(tham số retrieval, quota, giới hạn) nằm trong `services/backend/src/pharma_agent/settings.yaml`.

Mặc định LLM, embedding và reranker đều gọi OpenRouter (Qwen3.5-9B, Qwen3-Embedding-4B 2560 chiều,
Qwen3-Reranker-8B, bản Qwen3 reranker duy nhất OpenRouter phục vụ). Production cũng gọi OpenRouter nhưng embedding là Qwen3-Embedding-8B 4096 chiều
(`.env.production.example`). Corpus phải được import bằng đúng model embedding mà backend
dùng, nên corpus import ở local không dùng được cho production và ngược lại. Tạo `.env` ở root từ
`.env.example`, điền cùng một key OpenRouter vào ba biến `..._API_KEY`, rồi
`PHARMA_AUTH__JWT_SECRET`, `PHARMA_AUTH__CSRF_SECRET` và `PHARMA_AUTH__OTP_SECRET`.

Cách làm việc hằng ngày: chỉ chạy dữ liệu trong Docker, backend và frontend chạy trên máy.

```bash
docker compose --project-directory . -f devops/compose/compose.yaml up -d postgres qdrant
uv run --directory services/backend python scripts/migrate.py
uv run --directory services/backend python -m pharma_agent.main          # http://127.0.0.1:8000
npm --prefix services/frontend run dev                          # http://localhost:3000, Vite chuyển /api sang backend
```

Chạy cả stack trong Docker (trình duyệt vào qua nginx ở `http://localhost:8080`):

```bash
docker compose --project-directory . -f devops/compose/compose.yaml up -d --build
docker compose --project-directory . -f devops/compose/compose.yaml ps                              # chờ mọi service healthy
docker compose --project-directory . -f devops/compose/compose.yaml exec backend python scripts/check.py
docker compose --project-directory . -f devops/compose/compose.yaml exec backend python scripts/ask.py "Paracetamol người lớn uống tối đa bao nhiêu một ngày?"
```

- `backend-migrate` chạy `python scripts/migrate.py` một lần trước khi backend khởi động.
- Cookie phiên có cờ `Secure`, trình duyệt chỉ nhận qua `http://localhost`; mở stack qua HTTP bằng
  tên máy khác (ví dụ IP LAN) thì chạy với `COOKIE_SECURE=false`.
- Lần đầu cần nạp corpus: `uv run --directory services/backend python scripts/corpus.py import ../../lab/pharma-lab/data/corpus/formulary --collection formulary --publish`
  (trong Docker: `docker compose --project-directory . -f devops/compose/compose.yaml cp lab/pharma-lab/data/corpus/formulary backend:/tmp/bundle` rồi
  `docker compose --project-directory . -f devops/compose/compose.yaml exec backend python scripts/corpus.py import /tmp/bundle --collection formulary --publish`).
  Import in ra số đoạn cần embed và hỏi `Embed N chunks (~T tokens) with <model>? [y/N]` trước khi gọi
  endpoint (thêm `--yes` để bỏ qua câu hỏi). Embedding phải là model đã dùng khi import corpus; `/health` báo `CORPUS_NOT_READY` nếu metadata
  collection không khớp.

### Demo local một lệnh (`lab/pharma-lab/demo/demo_stack.sh`)

Dựng cả stack dưới project compose riêng `vipharmind-demo` (volume riêng, không đụng stack mặc định):
LLM Gemini qua CLIProxyAPI, embedding chạy CPU bằng llama.cpp, mã OTP và SMS ghi ra log backend.

```bash
lab/pharma-lab/demo/demo_stack.sh up        # build, chạy, nạp corpus nếu thiếu, kiểm tra; web http://localhost:8080
lab/pharma-lab/demo/demo_stack.sh reset-db  # xóa dữ liệu người dùng: Postgres, Qdrant mới, nạp lại corpus
lab/pharma-lab/demo/demo_stack.sh logs backend
lab/pharma-lab/demo/demo_stack.sh down
```

Chuẩn bị một lần trên máy mới:

1. Model GGUF: `devops/fetch-models.sh` (khoảng 9,2 GB vào `ai-models/gguf`, xem mục dưới).
2. Dữ liệu `lab/pharma-lab/data` (corpus bundle kèm vector tính sẵn) từ archive Kaggle riêng: `uv run pharma-lab data pull --kaggle-account <acc>`
   trong `lab/pharma-lab/` (xem `lab/pharma-lab/data/README.md`).
3. `devops/cli-proxy-api/config.yaml` theo bước 1 của mục "LLM qua CLIProxyAPI".
4. Volume token Gemini `vipharmind-demo_cli_proxy_auth`: `devops/compose/compose.demo.yaml` khai báo nó là volume
   external nên phải tạo trước, rồi đăng nhập vào đó dưới project `vipharmind-demo`:

   ```bash
   docker volume create vipharmind-demo_cli_proxy_auth
   docker compose -p vipharmind-demo --project-directory . -f devops/compose/compose.yaml -f devops/compose/compose.llm-proxy.yaml -f devops/compose/compose.demo.yaml \
     run --rm --no-deps -p 51121:51121 cli-proxy-api ./CLIProxyAPI --antigravity-login -no-browser
   ```

   Hoặc chép credential vào volume này như mục ProxyPal bên dưới (đổi `vipharmind_cli_proxy_auth`
   thành `vipharmind-demo_cli_proxy_auth`).

- Corpus nạp từ `$PHARMA_DATA_DIR/corpus/formulary` (mặc định `./pharma-lab/data`), chỉ nạp
  vector tính sẵn trong bundle, không embed lại; GGUF đọc từ `$GGUF_DIR` (mặc định `./ai-models/gguf`).
- Rerank mặc định tắt (`DEMO_RERANKER=none`, chỉ hybrid RRF): CPU laptop xử lý khoảng 100 token/giây với model
  0.6B, một vòng rerank 15 đoạn mất vài phút. Bật bằng `DEMO_RERANKER=<file GGUF>`.

### Chạy model trên CPU (`devops/compose/compose.local-models.yaml`)

Embedding và reranker chạy bằng llama.cpp trên máy thay cho OpenRouter, cần file GGUF trong
`ai-models/gguf`. `devops/fetch-models.sh` tải đúng các file compose và `lab/pharma-lab/demo/demo_stack.sh` dùng
(embedding 4B, reranker 0.6B và 4B bản `-vimed`) theo repo, commit và sha256 ở
`docs/superpowers/specs/2026-11-15-evaluation-design.md (phụ lục E)` mục 5, và kiểm sha256 sau khi tải; `devops/fetch-models.sh
reranker-0.6b` chỉ tải một model.

```bash
docker compose --project-directory . -f devops/compose/compose.yaml -f devops/compose/compose.local-models.yaml up -d                      # cả stack
docker compose --project-directory . -f devops/compose/compose.yaml -f devops/compose/compose.local-models.yaml up -d llama-embedding llama-reranker  # chỉ model, backend chạy trên máy
```

Backend chạy trên máy thì đổi các biến embedding và rerank trong `.env` ở root sang khối
"llama.cpp" có sẵn trong `.env.example`; container backend thì file override tự đặt.

- Hai model 4B chạy trên CPU nên lần đầu nạp model mất vài phút; backend chỉ khởi động khi
  embedding và reranker đã healthy.
- Đổi sang GGUF nhẹ hơn: đặt `LLAMA_EMBEDDING_MODEL` hoặc `LLAMA_RERANKER_MODEL` là tên file trong
  `ai-models/gguf`. Reranker chỉ chạy qua `/v1/rerank`, nên file GGUF phải là bản convert
  classifier (có tensor `cls.output.weight`); đặt `LLAMA_RERANKER_PROTOCOL=none` để bỏ rerank.
- Reranker trên CPU: `LLAMA_RERANKER_PARALLEL` (`-np`), `LLAMA_RERANKER_UBATCH_SIZE` (dùng chung cho `-b`
  và `-ub`, tối thiểu 4096 và phải chứa được prompt dài nhất), `LLAMA_RERANKER_CONTEXT_SIZE` (`-c`, bằng
  `-ub × (số slot + 1)`: một batch vật lý cộng prompt cuối của mỗi slot, mặc định 4096 × 5 = 20480)
  và `LLAMA_RERANKER_THREADS`; `RERANK_TIMEOUT_SECONDS` là timeout của backend cho một request rerank. Đo lại cho máy khác trong `lab/pharma-lab/`:
  `uv run pharma-lab rerank --run hybrid-qwen4b-p50-k30-rrf2 --backend local --benchmark --model qwen3-reranker:4b-q8_0`,
  rồi đặt các biến trong dòng `env=` lệnh in ra, với `RERANK_TIMEOUT_SECONDS` ít nhất gấp đôi
  `latency_p95_seconds`.

### LLM qua CLIProxyAPI (`devops/compose/compose.llm-proxy.yaml`)

1. Tạo `devops/cli-proxy-api/config.yaml` từ `config.example.yaml` cùng thư mục và thay `api-keys`;
   `PHARMA_LLM__DEFAULT__API_KEY` phải là một trong các key đó, model Gemini đặt theo khối
   "Gemini" trong `.env.example`.
2. Đăng nhập tài khoản Antigravity (Google) cho CLIProxyAPI. Lệnh in ra một URL: mở URL bằng trình
   duyệt trên cùng máy và đăng nhập; Google chuyển về `localhost:51121`, token được lưu vào volume
   `cli_proxy_auth` và lệnh tự kết thúc.

   ```bash
   docker compose --project-directory . -f devops/compose/compose.yaml -f devops/compose/compose.llm-proxy.yaml run --rm -p 51121:51121 cli-proxy-api ./CLIProxyAPI --antigravity-login -no-browser
   ```

   Nhà cung cấp khác dùng cờ tương ứng (`--codex-login`, `--claude-login`, ...), cổng callback đổi
   được bằng `--oauth-callback-port`.

   Nếu đã đăng nhập bằng ProxyPal trên Windows thì không cần đăng nhập lại: ProxyPal lưu đúng các
   file credential của CLIProxyAPI trong `C:\Users\<user>\.cli-proxy-api`, chỉ cần chép chúng vào
   volume (lệnh thay toàn bộ file `.json` cũ trong volume bằng bộ hiện tại của ProxyPal):

   ```bash
   docker run --rm -v vipharmind_cli_proxy_auth:/a -v /mnt/c/Users/<user>/.cli-proxy-api:/src:ro alpine \
     sh -c 'rm -f /a/*.json && cp /src/*.json /a/ && chmod 600 /a/*.json'
   ```

   `config.yaml` cũng có thể lấy từ `%APPDATA%\ProxyPal\proxy-config.yaml` (giữ khối `payload`,
   đổi `host` thành `""` và `auth-dir` thành `/root/.cli-proxy-api`). Credential là token OAuth
   có hạn, ProxyPal tự làm mới khi chạy, nên chép lại khi proxy của compose báo `auth_unavailable`.
3. `docker compose --project-directory . -f devops/compose/compose.yaml -f devops/compose/compose.llm-proxy.yaml up -d`. Hai override dùng chung
   được: thêm cả `-f devops/compose/compose.local-models.yaml`. `GET /v1/models` với key trong `config.yaml`
   liệt kê model gọi được; model Codex chỉ gồm những model tài khoản ChatGPT được dùng.

## Production

Frontend và backend đều chạy trên Vercel (Hobby, region Singapore): frontend là project
`vipharmind`, backend FastAPI là Vercel Function trong project `vipharmind-api` (tác vụ xuất bản
chạy ngay trong request, tối đa 300 giây). Postgres trên Neon (Singapore), vector trên Qdrant
Cloud, LLM, embedding và reranker qua OpenRouter, thư qua Resend. Trình duyệt chỉ gọi origin
Vercel; route `/api/*` của frontend chuyển tiếp sang backend nên cookie là first-party. Cron Vercel
gọi `/api/v1/health` mỗi ngày để Qdrant free không bị tạm dừng vì không hoạt động.

- Các bước dựng lần đầu và đường scale: `devops/README.md`.
- Backend: Vercel build khi push `main` (`[tool.vercel]` trong `services/backend/pyproject.toml`,
  `services/backend/vercel.json`). Chạy migration trước bằng
  `uv run python scripts/migrate.py --env-file ../../.env.production` trong `services/backend/`. Đẩy lại biến môi
  trường từ `.env.production` rồi redeploy: `uv run python devops/vercel/sync_env.py`.
  Không deploy backend bằng `vercel deploy` từ máy: CLI sẽ tải cả file `.env` lên.
- Frontend: mục *Deploy to Vercel* trong `services/frontend/README.md`.
- Script trỏ vào production từ máy mình (trong `services/backend/`): `uv run python scripts/<tên>.py --env-file ../../.env.production ...`
  (mẫu ở `.env.production.example`).

## Môi trường Python

`backend` và `pharma-lab` là member của một uv workspace (`pyproject.toml` ở root): chung một
`uv.lock` và một `.venv` ở root. Runtime chỉ là `backend`; `pharma-lab` là công cụ nội bộ nên
mọi thư viện của nó nằm trong dev group, image Docker của backend không chứa chúng.

Cài một lần ở root:

```bash
uv sync
```

Chỉ chạy `uv sync` ở root: chạy trong một project sẽ gỡ khỏi `.venv` chung các gói của project
kia. Trong từng project dùng `uv run ...`, lệnh này không gỡ gói nào. Trong IDE, mở thư mục root
và chọn interpreter `.venv/bin/python`.

## Chuẩn tooling chung

Mọi project Python trong repo dùng cùng một chuẩn, không project nào được tắt rule riêng:

- **Python** 3.12, ghi trong `.python-version` ở root; môi trường do `uv` quản lý.
- **uv** pin bằng `required-version` trong `pyproject.toml` ở root; image backend và hook
  `uv-lock` dùng đúng phiên bản đó.
- **Build backend** `uv_build`.
- **Ruff**: cấu hình duy nhất ở `ruff.toml` tại root; `pyproject.toml` của từng project chỉ
  `extend` file này và khai báo `src`.
- **Pyrefly**: `pyrefly.toml` giống hệt nhau ở mọi project, không tắt nhóm lỗi nào;
  cảnh báo cũng phải bằng 0.
- **Pytest**: `asyncio_mode = "auto"`, `--import-mode=importlib`, test cần Docker gắn marker
  `integration`.
- **import-linter**: ranh giới tầng của backend và pharma-lab là contract trong
  `[tool.importlinter]` của `pyproject.toml` từng project; `uv run lint-imports` kiểm tra,
  pre-commit chạy nó khi file `.py` hoặc `.toml` của project đổi. Không thêm `ignore_imports`.
- **Phiên bản dev tool** (`ruff`, `pyrefly`, `pytest`, `pytest-asyncio`, `pre-commit`,
  `import-linter`) pin một lần trong dev group của `pyproject.toml` ở root.
- **Dockerfile** nằm trong `devops/docker/<tên>.Dockerfile`, kèm `<tên>.Dockerfile.dockerignore`
  (context build là root repo); hadolint kiểm tra trong pre-commit.

Lỗi lint hoặc lỗi kiểu được sửa trong code, không dùng `# noqa`, `# type: ignore` hay tắt rule.

## Kiểm tra

Quy tắc bố cục, vị trí test và ranh giới import của cả ba project tóm tắt ở `AGENTS.md`; quy ước
viết code (kiến trúc, docstring, độ dài hàm, test, API, lỗi) ở `docs/engineering-guide.md`.
Chạy trong từng project:

```bash
uv run ruff check src tests && uv run ruff format --check src tests
uv run pyrefly check --min-severity warn
uv run lint-imports
uv run pytest -q
```

Backend còn đo độ phủ test trên toàn bộ bộ test, kể cả test tích hợp (cần Docker; ngưỡng trong
`docs/engineering-guide.md`):

```bash
uv run pytest -m "" --cov=src --cov-fail-under=80 -q
```

Pre-commit dùng chung cho cả repo, cài một lần từ root:

```bash
uv run pre-commit install
uv run pre-commit run --all-files
```

GitHub Actions (`.github/workflows/ci.yml`) chạy lại các kiểm tra này trên server khi push lên
`v2.0.0`, `camera-ready`, `main` và trên mọi pull request: job Python và frontend chỉ chạy khi
file của project đổi, gitleaks luôn quét các commit được
push. Test `integration` (cần Docker) và e2e Playwright (cần Postgres, Qdrant) không chạy trên CI.
