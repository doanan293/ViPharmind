# pharma-agent backend

Backend AI agent tra cứu thuốc trên corpus Dược thư Quốc gia. Thiết kế:
the current backend architecture and corpus specifications.

## Chạy lần đầu

```bash
uv sync                         # ở repo root: một .venv chung cho cả uv workspace
cd services/backend
cp ../../.env.example ../../.env   # điền key OpenRouter và các secret auth (một .env chung ở root)
```

Cần Postgres và Qdrant từ `devops/compose/compose.yaml` ở repo root (`docker compose --project-directory . -f devops/compose/compose.yaml up -d postgres qdrant`).
LLM, embedding và reranker mặc định gọi OpenRouter theo `.env`; muốn chạy model trên máy hoặc LLM
qua CLIProxyAPI thì xem `devops/compose/compose.local-models.yaml` và `devops/compose/compose.llm-proxy.yaml` trong README ở
root. Corpus nằm trong schema `corpus` của Postgres; Qdrant chỉ là
index (alias `chunks_current`). Nạp một knowledge bundle và publish trước khi hỏi:

```bash
uv run python scripts/migrate.py
uv run python scripts/corpus.py import ../../lab/pharma-lab/data/corpus/formulary --collection formulary --publish
```

LLM, embedding và reranker đổi được sang OpenAI cloud hoặc server tự host chỉ bằng
`base_url`, `api_key`, `model` trong `.env`.

```bash
uv run python scripts/check.py                      # kiểm tra kết nối
uv run python scripts/ask.py "Paracetamol người lớn uống bao nhiêu?"
uv run python scripts/ask.py "..." --json           # kèm trace đầy đủ
```

## Chạy toàn bộ bằng Docker

Stack đầy đủ (backend, frontend, nginx, Postgres, Qdrant) chạy bằng `devops/compose/compose.yaml` ở repo root; xem
mục *Chạy local* trong README ở root.

## Chạy HTTP API

```bash
docker compose --project-directory . -f devops/compose/compose.yaml up -d postgres qdrant     # chạy từ repo root
cd services/backend
uv run python scripts/migrate.py
uv run python -m pharma_agent.main            # http://127.0.0.1:8000/docs
```

Cần `PHARMA_AUTH__JWT_SECRET` và `PHARMA_AUTH__CSRF_SECRET` (mỗi giá trị ít nhất 32 ký tự) trong
`.env`. Không có `PHARMA_LLM__DEFAULT__API_KEY` thì API vẫn chạy, riêng chat trả 503
`AGENT_UNAVAILABLE`.

### Xác thực

- **Trình duyệt**: cookie `pharma_session` (HttpOnly, `SameSite=Lax`, `Secure` theo
  `PHARMA_AUTH__COOKIE_SECURE`, sống `PHARMA_AUTH__SESSION_LIFETIME_SECONDS` giây, mặc định 7 ngày).
  Phiên lưu trong bảng `access_tokens`; đăng xuất xoá phiên trong DB.
- **CSRF**: request có cookie `pharma_session` với method không an toàn (POST, PATCH, PUT, DELETE)
  phải gửi header `x-csrftoken` bằng giá trị cookie `csrftoken` (cookie này có sau request GET
  đầu tiên, ví dụ `/users/me`). Thiếu hoặc sai trả 403 `CSRF_FAILED`.
- **Google OAuth** (khi đặt `PHARMA_AUTH__GOOGLE_CLIENT_ID` và `PHARMA_AUTH__GOOGLE_CLIENT_SECRET`):
  frontend gọi `GET /api/v1/auth/google/authorize`, Google chuyển về
  `{PHARMA_AUTH__FRONTEND_URL}/auth/google/callback`, frontend gọi
  `GET /api/v1/auth/google/callback?code=…&state=…` và nhận 204 kèm cookie `pharma_session`.
  Google chỉ tự liên kết vào tài khoản có cùng email **đã xác minh**.
- **Mã OTP 6 số** (hạn 10 phút, dùng một lần, sai quá 5 lần thì hết hiệu lực) cho xác minh
  email (`/auth/email/verify/request`, `/auth/email/verify`), quên mật khẩu
  (`/auth/password/forgot`, `/auth/password/reset`), đăng nhập bằng số điện thoại
  (`/auth/phone/request`, `/auth/phone/login`, số chưa có tài khoản thì được tạo) và đổi
  email hoặc số điện thoại trong cài đặt (`/account/email`, `/account/phone`, kèm `/confirm`).
  Đăng ký phải xác minh email trước khi đăng nhập bằng mật khẩu: không xác minh thì
  `/auth/cookie/login` trả 403 `EMAIL_NOT_VERIFIED`. Xác minh đúng mã thì được đăng nhập luôn.
- **Giới hạn**: gửi mã tối đa 5 lần mỗi giờ cho một địa chỉ (cách nhau 60 giây cho cùng một
  mục đích) và 20 lần mỗi giờ cho một IP; đăng nhập sai 10 lần trong 15 phút theo email hoặc IP.
  Vượt giới hạn trả 429 kèm `Retry-After`.
  Đếm theo IP cần biết IP thật của khách: phía sau reverse proxy (Vercel, nginx) đặt
  `PHARMA_API__TRUSTED_PROXY_HOPS` bằng số proxy tin cậy nối thêm vào `X-Forwarded-For` (Vercel: 1,
  vì Vercel ghi đè header bằng IP người gọi; đo bằng IP mà bucket rate limit ghi lại).
  Mặc định 0 là dùng IP của kết nối TCP và bỏ qua header, để khách không tự giả IP.
- **Cài đặt tài khoản**: `GET/PATCH /users/me`, `PUT /account/password`,
  `DELETE /account/oauth/google`, `GET/DELETE /account/sessions`.
- **Gửi mã**: `PHARMA_EMAIL__PROVIDER` là `log` (mã chỉ hiện trong log backend, dùng khi chạy
  local), hoặc `resend`. Chưa xác minh domain gửi thư trên Resend thì chỉ gửi được từ
  `onboarding@resend.dev` tới email của chính chủ tài khoản Resend. SMS hiện chỉ có `log`;
  `PHARMA_SMS__ALLOWED_COUNTRY_CODES` (mặc định `["VN"]`) giới hạn nước nhận SMS. Cần đặt
  `PHARMA_AUTH__OTP_SECRET` (ít nhất 32 ký tự), nếu thiếu thì các luồng tài khoản bị tắt.

Luồng cookie bằng curl (curl coi `localhost` là origin an toàn nên giữ cookie `Secure`):

```bash
JAR=$(mktemp)
curl -s -c "$JAR" -b "$JAR" -X POST localhost:8000/api/v1/auth/register \
  -H 'content-type: application/json' -d '{"email":"an@example.com","password":"S3cure-password!"}'
# Với PHARMA_EMAIL__PROVIDER=log, mã 6 số nằm trong log backend ("email provider is 'log'").
curl -s -c "$JAR" -b "$JAR" -X POST localhost:8000/api/v1/auth/email/verify \
  -H 'content-type: application/json' -d '{"email":"an@example.com","code":"123456"}'  # 204, đã đăng nhập
curl -s -c "$JAR" -b "$JAR" localhost:8000/api/v1/users/me          # nhận thêm cookie csrftoken
CSRF=$(awk '$6 == "csrftoken" {print $7}' "$JAR")
CONVERSATION=$(curl -s -c "$JAR" -b "$JAR" -X POST localhost:8000/api/v1/conversations \
  -H "x-csrftoken: $CSRF" | python -c 'import sys, json; print(json.load(sys.stdin)["id"])')
curl -N -c "$JAR" -b "$JAR" -X POST localhost:8000/api/v1/chat/stream -H "x-csrftoken: $CSRF" \
  -H 'content-type: application/json' \
  -d "{\"message\":\"Paracetamol người lớn uống bao nhiêu?\",\"conversation_id\":\"$CONVERSATION\"}"
curl -s -c "$JAR" -b "$JAR" -X POST localhost:8000/api/v1/auth/cookie/logout -H "x-csrftoken: $CSRF"
```

### Dạng stream

`POST /api/v1/chat/stream` theo AI SDK UI Message Stream v1 (encoder `pharma_agent.api.ui_stream`).
Header phản hồi: `x-vercel-ai-ui-message-stream: v1`, `Cache-Control: no-cache`,
`X-Accel-Buffering: no`. Mỗi frame chỉ có một dòng `data: {json}` (không có `event:`), ping
keepalive dạng comment mỗi 15 giây, frame cuối là `data: [DONE]`.

| Chunk | Nội dung |
| --- | --- |
| `{"type":"start","messageId":…}` | Chunk đầu; `messageId` là ID tin nhắn trợ lý |
| `{"type":"data-conversation","transient":true,"data":{"id":…,"title":…}}` | Chunk thứ hai; không lưu vào tin nhắn |
| `{"type":"data-phase","id":"phase","data":{"phase":…,"round":…}}` | `phase` là `guarding`, `understanding`, `searching`, `reading` hoặc `answering`; `round` chỉ có khi `searching`; cùng `id` nên client cập nhật tại chỗ |
| `{"type":"data-evidence","id":"evidence","data":{"items":[…]}}` | Mỗi item: `index`, `source`, `title`, `section`, `startPage`, `endPage` (`null` khi không có), `snippet` |
| `{"type":"text-start","id":"text"}`, `{"type":"text-delta","id":"text","delta":…}`, `{"type":"text-end","id":"text"}` | Câu trả lời; marker `[n]` không bị cắt giữa hai `text-delta` |
| `{"type":"source-document","sourceId":…,"mediaType":"text/markdown","title":…,"providerMetadata":{"pharma":{…}}}` | Sau `text-end`, một chunk cho mỗi `[n]`: `sourceId` là `chunk_version_id`, `title` là `"{title} › {section}"`, `pharma` gồm `index`, `source`, `title`, `section`, `startPage`, `endPage`, `snippet`, `isCurrent` |
| `{"type":"finish","finishReason":…,"messageMetadata":{…}}` | Chunk cuối trước `[DONE]`; `finishReason` là `error` khi `status` là `error` hoặc `timeout`, còn lại `stop`; `messageMetadata` gồm `status`, `errorCode`, `usage`, `runId`, `persisted`, `createdAt` |

Mọi lỗi REST và lỗi trước khi stream bắt đầu trả `application/problem+json` (RFC 9457):
`type`, `title`, `status`, `detail`, `code`, thêm `errors` khi 422.

| Endpoint (tiền tố `/api/v1`) | Mô tả |
| --- | --- |
| `POST /auth/register` | Đăng ký |
| `POST /auth/cookie/login`, `POST /auth/cookie/logout` | Đăng nhập, đăng xuất bằng cookie (trình duyệt) |
| `GET /auth/google/authorize`, `GET /auth/google/callback` | Google OAuth, đăng nhập bằng cookie |
| `GET/PATCH /users/me`, `GET/PATCH/DELETE /users/{id}` | Người dùng hiện tại; quản trị người dùng (superuser) |
| `POST /chat/stream`, `POST /chat` | Hỏi đáp một lượt (UI Message Stream hoặc JSON) |
| `POST /conversations`, `GET /conversations?limit=&cursor=` | Tạo hội thoại; danh sách `{items, next_cursor}` |
| `GET/PATCH/DELETE /conversations/{id}` | Xem, đổi tên, xoá hội thoại |
| `GET /conversations/{id}/messages?limit=&cursor=` | Lịch sử dạng `UIMessage`, phân trang cursor |
| `GET /messages/{message_id}/citations/{index}` | Toàn văn khối mà mô hình đã đọc cho citation |
| `POST /messages/{message_id}/feedback` | Đánh giá câu trả lời (`up`/`down`), gửi score sang Langfuse |
| `GET /health` | Postgres, `corpus` (collection Qdrant khớp model embedding và mọi collection trong `PHARMA_RETRIEVAL__COLLECTIONS` có release hiện hành; nếu không, `reasons.corpus = "CORPUS_NOT_READY"`), trạng thái agent |

Schema OpenAPI cho frontend: `uv run python scripts/export_openapi.py --output ../frontend/openapi.json`.

## Quan sát và dọn dẹp

Đặt `PHARMA_LANGFUSE__PUBLIC_KEY`, `PHARMA_LANGFUSE__SECRET_KEY` và `PHARMA_LANGFUSE__HOST`
để bật Langfuse. Mỗi lượt hỏi đáp là một trace tên `chat_turn`, gắn `session` là hội thoại
và `user` là người dùng. Các bước của graph, mọi lời gọi LLM và embedding, cùng bước rerank đều nằm trong trace đó. Feedback
của người dùng được ghi thành score `user_feedback` (1 là up, 0 là down) trên cùng trace.

Phiên cookie hết hạn không tự bị xoá khỏi `access_tokens` (fastapi-users chỉ bỏ qua chúng).
Xoá một tổ chức chỉ đánh dấu các collection của nó là đã xoá (các chunk được hội thoại trích dẫn
phải còn), nên release và điểm trên Qdrant của chúng cần được thu hồi sau. Trên Vercel, cron
trong `vercel.json` gọi `GET /api/v1/maintenance/daily` mỗi ngày (20:00 UTC) để làm cả hai việc,
phần purge có giới hạn thời gian để nằm trong 300 giây; collection còn lại được xử lý ở lần sau.
Endpoint chỉ nhận header `Authorization: Bearer <CRON_SECRET>` (Vercel tự gửi khi project có biến
`CRON_SECRET`, không có tiền tố `PHARMA_`) và không nằm trong tài liệu OpenAPI. Chạy tay:

```bash
uv run python scripts/cleanup_sessions.py
uv run python scripts/corpus.py purge-deleted
```

Quyền superadmin chỉ cấp trên server:

```bash
uv run python scripts/superadmin.py grant ban@example.com   # revoke, list
```

## Tổ chức, collection và xuất bản

- Collection thuộc một người dùng, một tổ chức, hoặc hệ thống (bộ `formulary` nạp bằng
  `corpus import`, luôn công khai). Chỉ superadmin đặt được mức công khai.
- Chat tìm trong mọi collection người dùng được thấy; `collection_ids` của hội thoại thu hẹp
  phạm vi. Quyền được đọc lại ở mỗi lượt hỏi.
- Tài liệu soạn trong app được dựng thành knowledge bundle và nạp bằng đúng pipeline của CLI.
  `POST /collections/{id}/publish` tạo một job; local chạy trong tiến trình sau khi trả
  lời, production trên Vercel chạy ngay trong request xuất bản (`PHARMA_JOBS__DISPATCHER=inline`,
  tối đa 300 giây). Job mở quá `PHARMA_JOBS__STALE_AFTER_SECONDS` giây (mặc định 330) được coi
  là không còn ai chạy, nên lần xuất bản sau được thay chỗ nó.

## Server E2E

Playwright của frontend chạy backend bằng server E2E: app thật trên Postgres và Qdrant thật,
LLM giả theo kịch bản và embedding giả 4 chiều. Mọi thứ giả nằm trong `tests/`, code production
không có cờ "chế độ giả".

```bash
docker compose --project-directory . -f devops/compose/compose.yaml up -d postgres qdrant     # chạy từ repo root
cd services/backend
uv run python -m tests.e2e.server --port 8001
```

- Mỗi lần khởi động: xoá và tạo lại database của `E2E_POSTGRES_DSN` (mặc định
  `postgresql+psycopg://vipharmind:vipharmind@localhost:5433/pharma_e2e`; tên database phải chứa `e2e`),
  chạy migration, xoá collection `chunks_fake_embedding_4d` trong `E2E_QDRANT_URL` (mặc định
  `http://localhost:6333`), import và publish bundle `tests/fixtures/knowledge_bundle_small`.
  Index dùng alias riêng `e2e_chunks_current` (`PHARMA_RETRIEVAL__QDRANT_COLLECTION`), nên database dev
  `vipharmind` và alias `chunks_current` không bị động tới.
- Kịch bản theo câu hỏi: chứa `[e2e:blocked]` thì lượt kết thúc `blocked`; chứa `[e2e:timeout]`
  thì `timeout` sau 5 giây; còn lại là câu trả lời có citation `[1]`.
- Cookie phiên không đặt `Secure` để mọi trình duyệt nhận qua `http://`.

## Kiểm tra

```bash
uv run ruff check src tests && uv run ruff format --check src tests
uv run pyrefly check
uv run lint-imports            # ranh giới tầng, contract trong pyproject.toml
uv run pytest -q                 # unit
uv run pytest -q -m integration  # cần Docker (Qdrant thật)
```

## Bố cục

- `src/pharma_agent/domain`: Python thuần, không framework. Aggregate `AgentRun`, retrieval,
  guardrail, prompt.
  Chunk là đơn vị đọc: `chunk_document` gộp các mục liền kề của một tài liệu thành chunk khoảng
  1.024 token, và LLM đọc đúng text chunk đó, không hydrate. Mỗi vòng hybrid lấy 40 ứng viên,
  reranker giữ 5 chunk (`rerank.top_n`); tối đa 3 vòng, evidence tối đa 60.000 ký tự.
- `src/pharma_agent/application`: use case theo từng feature (`chat`, `conversation`,
  `feedback`, `memory`, `corpus`), gồm cả vòng lặp agentic RAG trên LangGraph và progress events.
- `src/pharma_agent/infra`: adapter cho các port của `domain` (OpenAI, Qdrant, llama.cpp, Postgres).
- `src/pharma_agent/shared`: settings và vài kiểu dùng chung, không import tầng nào khác.
- `src/pharma_agent/api`: router FastAPI và `api/composition/` (nơi duy nhất ghép adapter vào service).
- `src/pharma_agent/main.py`: chạy API. Không có CLI trong package; việc vận hành là script trong `scripts/`.

Quy tắc phụ thuộc được ép bằng import-linter, contract trong `[tool.importlinter]` của `pyproject.toml`, chạy `uv run lint-imports`:

- Thứ tự `api` → `application | infra` → `domain` → `shared`; `application` và `infra` không import nhau.
- `domain` không dùng framework. `application` chỉ chạm tới DB, SDK hay HTTP qua các port của `domain`.
- Mỗi feature trong `application/` chỉ import chính nó và các module chung ở gốc
  `application/` (`errors`, `progress`, `pagination`). Use case của nhiều feature được ghép ở `api`.
- `scripts/` (check, ask, migrate, corpus, superadmin, cleanup_sessions, export_openapi) tự ghép
  dependency qua `api/composition`, rồi gọi `application`.

Mỗi feature trong `application/<feature>/` có một `service.py` với class `<Feature>Service`.
Mỗi method công khai là một use case. Một use case chỉ tách thành class riêng trong file
riêng khi nó lớn hoặc cần dependency riêng, như `ImportKnowledgeBundle` hay
`SummarizeConversation`. Router gọi service qua `Container`, không gọi thẳng repository.
