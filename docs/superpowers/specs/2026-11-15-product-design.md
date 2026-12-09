# Sản phẩm ViPharmind (design)

Ngày: 2026-11-15, gom lại 2026-12-09. Bốn phần mô tả mã hiện hành trên nhánh `v2.0.0`: **A** tài khoản và
tổ chức, **B** backend agent và API, **C** corpus, pipeline dữ liệu và rerank, **D** frontend. Số mục
(ví dụ "mục 4.5") giữ như trong từng phần; luật kiến trúc chung ở `docs/engineering-guide.md`. Ranh giới
lab/production và bundle v2 ở `2026-12-09-lab-production-split-design.md`, thay phần cũ ghi ở đầu mỗi phần.


## Phần A. Tài khoản, tổ chức và phân quyền, tự nạp nội dung, ra mắt sản phẩm

Ngày: 2026-11-15. Trạng thái: thiết kế hiện hành, mô tả đúng mã trên nhánh `v2.0.0`. Gom từ năm file
spec và plan ngày 2026-10-10 (xem mục Lịch sử quyết định).

### 1. Mục tiêu và phạm vi

ViPharmind chạy như một sản phẩm cho người dùng thật, không chỉ là bản demo của luận văn. Spec này
bao bốn phần dính nhau:

1. **Tài khoản.** Đăng ký, đăng nhập bằng email và mật khẩu, số điện thoại và mã SMS, hoặc Google, cả
   ba gắn vào một tài khoản. Mọi bước xác minh dùng mã OTP 6 số. Người dùng tự quản lý cách đăng nhập
   và phiên đăng nhập.
2. **Tổ chức và phân quyền.** Người dùng tạo tổ chức, mời người khác qua email với ba vai trò owner,
   editor, member. Collection thuộc một người dùng, một tổ chức hoặc hệ thống, với ba mức hiển thị.
   Superadmin quản trị mọi dữ liệu. Thao tác thay đổi quyền và dữ liệu được ghi nhật ký.
3. **Tự nạp nội dung.** Owner, editor soạn hoặc tải tài liệu Markdown, thêm thuật ngữ và tên gọi dân
   gian, rồi xuất bản collection qua đúng pipeline nạp corpus hiện có, trong hạn mức.
4. **Ra mắt.** Frontend và backend trên Vercel Hobby, dữ liệu trên Neon và Qdrant Cloud, model qua
   OpenRouter, thư qua Resend, chi phí gần bằng không ở quy mô ra mắt.

Yêu cầu chung: an toàn ở mức production (không lưu mã hay token gốc, giới hạn số lần thử và gửi, không
để lộ tài khoản hay tổ chức nào tồn tại), backend không giữ trạng thái (mọi trạng thái nằm trong
Postgres) để đổi host hay chạy nhiều instance mà không sửa mã.

Thuộc mảng khác, chỉ liên kết:

- Agent dược, luồng chat, `ReleaseScope` dùng trong retrieval: `2026-11-15-product-design.md`.
- Pipeline nạp corpus (`import_bundle`, release, chunk, embedding, Qdrant, chuẩn hoá dữ liệu corpus ở
  migration 0016 và 0021): `2026-11-15-product-design.md`.
- Quy tắc giao diện shadcn, cấu trúc feature của frontend: `2026-11-15-product-design.md`.
- Luật import một chiều backend và frontend: `docs/engineering-guide.md`.

### 2. Tài khoản

#### 2.1 Quyết định

| Chủ đề | Quyết định |
| --- | --- |
| Nền tảng | fastapi-users trong backend, session cookie và CSRF. Không dùng dịch vụ auth bên ngoài. Chỉ có cookie login; JWT bearer login đã bỏ vì nó bỏ qua việc thu hồi phiên |
| Xác minh | Mã OTP 6 số, hạn 10 phút, dùng một lần, sai quá 5 lần thì hết hiệu lực. Tạo mã mới huỷ mọi mã chưa dùng cùng `(purpose, destination)`. Không mount router verify, reset bằng link của fastapi-users |
| Lưu mã | HMAC-SHA256 với khoá `PHARMA_AUTH__OTP_SECRET`, gộp `purpose`, `destination` và mã; so bằng `hmac.compare_digest` |
| Xác minh email cần mật khẩu | `POST /auth/email/verify` nhận `{email, code, password}`; tài khoản có mật khẩu thì bắt buộc đúng mật khẩu, dùng chung giới hạn đăng nhập sai. Lý do: xác minh xong là đăng nhập, nên chỉ có mã thì chủ hộp thư chiếm được tài khoản người khác đăng ký bằng địa chỉ của họ. Không có mật khẩu thì đi đường quên mật khẩu, vốn thay mật khẩu |
| Tài khoản chỉ có số điện thoại | `user.email` NULL được; mật khẩu ngẫu nhiên không ai biết, `password_set = false` (giống tài khoản tạo qua Google) |
| Liên kết Google | Chỉ tự liên kết khi email Google trùng một email **đã xác minh**; email chưa xác minh trả `OAUTH_USER_ALREADY_EXISTS`. Tài khoản chưa có email liên kết Google thì nhận luôn email Google, trừ khi email đó thuộc tài khoản khác. Nút Google ẩn khi chưa cấu hình client (`google_sign_in_enabled`) |
| Gửi thư | Port `EmailSender`, adapter `resend` (production, HTTPS API) và `log` (local, test) |
| Gửi SMS | Port `SmsSender`, adapter `log`. Production chạy `PHARMA_SMS__PROVIDER=none`: API SMS trả `503 PHONE_SIGN_IN_DISABLED`, giao diện ẩn tab số điện thoại. Chỉ gửi tới số trong `allowed_country_codes` (mặc định `["VN"]`) |
| Cách gửi | Gửi ngay trong request, vì serverless function có thể bị đóng băng sau khi trả lời. Gửi lỗi thì mã bị huỷ, trả `503 DELIVERY_FAILED` |
| Ngôn ngữ thư | Lấy từ header `Accept-Language`; frontend đặt header này theo ngôn ngữ giao diện |
| Không lộ tài khoản | `forgot`, `verify/request` luôn trả `202`; giới hạn gửi áp dụng trước khi tra tài khoản |

Cách đăng nhập còn hiệu lực: mật khẩu (khi `password_set` và email đã xác minh), số điện thoại đã
xác minh, Google đã liên kết. Không thao tác nào được đưa số cách đăng nhập về 0
(`LAST_SIGN_IN_METHOD`).

#### 2.2 Luồng

| Luồng | Quy tắc |
| --- | --- |
| Đăng ký email | Tên, email, mật khẩu (8–128 ký tự) → tài khoản chưa xác minh, gửi mã → nhập mã và mật khẩu → xác minh và đăng nhập |
| Đăng nhập email | Email chưa xác minh trả `403 EMAIL_NOT_VERIFIED`; frontend tự gửi mã và chuyển sang bước nhập mã |
| Đăng nhập số điện thoại | Số (chuẩn hoá E.164 bằng `phonenumbers`, "0912 345 678" và "+84 91 234 5678" là một số) → mã SMS → số mới thì tạo tài khoản, có rồi thì đăng nhập |
| Quên mật khẩu | Email → mã → mật khẩu mới, mọi phiên cũ bị đăng xuất |
| Đổi email, số điện thoại | Mã gửi tới địa chỉ mới, xác nhận xong mới đổi; địa chỉ thuộc tài khoản khác báo `EMAIL_ALREADY_USED`, `PHONE_ALREADY_USED` |
| Đặt, đổi mật khẩu | Chưa từng đặt thì không cần mật khẩu cũ; đã đặt thì bắt buộc (`CURRENT_PASSWORD_INVALID`) |
| Gỡ Google | `409` nếu đó là cách đăng nhập cuối cùng |
| Phiên | Danh sách (user agent, IP, lần dùng gần nhất), đăng xuất một phiên hoặc mọi phiên khác; thu hồi phiên đang dùng thì request sau nhận `401` |

#### 2.3 Dữ liệu

- `user`: `email` NULL được, unique không phân biệt hoa thường (index `lower(email)`, migration 0014);
  `phone_number` E.164 unique; `email_verified_at`, `phone_verified_at`; `password_set`;
  `display_name`; `CHECK (email IS NOT NULL OR phone_number IS NOT NULL)`. `is_verified` của
  fastapi-users đúng khi một trong hai địa chỉ đã xác minh. `is_superuser` là cờ superadmin.
  `text_quota_bytes`, `collection_quota` ghi đè hạn mức (mục 4.4).
- `one_time_codes`: `purpose` (`verify_email`, `reset_password`, `change_email`, `phone_login`,
  `change_phone`), `channel`, `destination`, `user_id` NULL được, `code_hash`, `expires_at`, `attempts`,
  `consumed_at`; index `(purpose, destination, created_at)`.
- `rate_limit_buckets`: một dòng mỗi `key` (khoá chính), cửa sổ mở ở lần đầu của key (migration 0015),
  tăng bằng `INSERT ... ON CONFLICT DO UPDATE`.
- `access_tokens`: thêm `user_agent`, `ip_address`, `last_used_at`.

Giới hạn: gửi mã tới một địa chỉ 5 lần mỗi giờ, cách nhau tối thiểu 60 giây; từ một IP 20 lần mỗi giờ
(`PHARMA_AUTH__CODE_SENDS_PER_IP_PER_HOUR`; stack demo local đặt 1000 vì mọi tài khoản demo gửi từ cùng một máy);
đăng nhập sai 10 lần trong 15 phút theo tài khoản và theo IP (`PHARMA_AUTH__LOGIN_FAILURES_PER_WINDOW`; stack demo
đặt 1000). Vượt thì `429 RATE_LIMITED` kèm
`Retry-After`; nút "Gửi lại" ở frontend đếm ngược theo đúng số giây đó.

IP của khách: chỉ tin `X-Forwarded-For` khi request đi qua proxy của chính frontend (header secret
`API_PROXY_SECRET` khớp `PHARMA_API__PROXY_SECRET`), với `PHARMA_API__TRUSTED_PROXY_HOPS=1` trên Vercel. Stack
`compose.yaml` đặt `PHARMA_API__TRUSTED_PROXY_HOPS=1` cho nginx, không cần secret: backend không mở cổng ra ngoài nên
mọi request đều qua nginx, và backend đọc entry phải nhất do nginx thêm, nên khách không giả được IP.

#### 2.4 Thành phần

`domain/account` (models, `phone`, `codes`, `passwords`, ports), `application/account` (`AccountService`,
`AccountPolicy`, `AccountView`, nội dung thư hai ngôn ngữ), `infrastructure/notifications`
(email, sms, factory), `infrastructure/auth/users.py` (`UserManager` ghi đè: chặn email chưa xác minh,
giới hạn đăng nhập sai, quy tắc liên kết Google; phiên có theo dõi), adapter Postgres cho tài khoản,
mã, giới hạn, phiên. Router `api/routers/account.py` phục vụ luồng OTP, `/users/me` (trả `AccountView`
vì `UserRead` của fastapi-users không cho email NULL) và cài đặt tài khoản.

`AccountView` gồm `email`, `phone_number` (NULL được), `email_verified`, `phone_verified`,
`password_set`, `google_linked`, `is_superadmin`, `memberships`, `phone_sign_in_enabled`,
`google_sign_in_enabled`. `/api/v1/health` cũng báo hai cờ `*_sign_in_enabled` để trang công khai biết
mà không cần đăng nhập.

### 3. Tổ chức và phân quyền

#### 3.1 Quyết định

| Chủ đề | Quyết định |
| --- | --- |
| Ai đặt mức công khai | Chỉ superadmin. Nội dung công khai vào câu trả lời của mọi người, với dữ liệu thuốc phải có người kiểm soát |
| Owner | Nhiều owner được, luôn còn ít nhất một (`LAST_OWNER`). Người tạo là owner đầu tiên |
| Ai mời | Mọi thành viên. Lời mời của owner, editor gửi thư ngay; của member chờ owner hoặc editor duyệt rồi thư mới đi |
| Vai trò qua lời mời | owner mời mọi vai trò; editor mời editor hoặc member; member chỉ mời member |
| Lời mời | Hạn 7 ngày từ lúc gửi thư. Token chỉ lưu sha256. Chỉ tài khoản có email **đã xác minh** trùng email được mời mới nhận được. Mỗi tổ chức tối đa một lời mời đang mở cho một email. Lời mời thuộc tổ chức, nên vẫn nhận được sau khi người mời rời đi |
| Nhật ký | Tổ chức: owner, editor xem toàn bộ, kể cả thao tác của superadmin; member không xem. Cá nhân: mỗi người xem sự kiện về tài khoản và collection riêng |
| Superadmin | Cấp, thu hồi chỉ bằng CLI trên server (`pharma-agent superadmin grant|revoke|list`). Đọc và ghi mọi dữ liệu. Đọc hội thoại người khác **không ghi nhật ký**; thao tác ghi vẫn vào nhật ký với `actor_was_superadmin`. Trang Chính sách quyền riêng tư nêu rõ điều này |
| Khoá tài khoản | `is_active = false`, xoá luôn mọi phiên |
| Xoá tổ chức | Gõ lại tên để xác nhận. Collection của tổ chức bị **xoá mềm** (`deleted_at`), không cascade, vì chunk đã được hội thoại trích dẫn phải còn để câu trả lời cũ giữ nguồn. Bảo trì hằng ngày gỡ index và retire release của chúng |
| Tính quyền khi tìm kiếm | Tính trong Postgres ở mỗi lượt hỏi rồi lọc Qdrant theo release. Không chép quyền vào payload Qdrant, không dùng Row-Level Security. Rời tổ chức có hiệu lực ngay lượt hỏi kế tiếp |
| Phạm vi chat | Mặc định mọi collection người dùng thấy; thu hẹp theo từng hội thoại (`conversations.collection_ids`, NULL là tất cả, `{}` không hợp lệ). Phạm vi rỗng thì trả lời rằng không có nguồn, không gọi Qdrant |
| `formulary` | Collection công khai của hệ thống, chỉ nạp bằng CLI |

#### 3.2 Bảng quyền

Cài trong `domain/access/policy.py` (hàm thuần, superadmin qua mọi kiểm tra về dữ liệu; rời tổ chức
và quy tắc chờ duyệt chỉ áp cho superadmin qua thành viên thật).

| Hành động | owner | editor | member | người ngoài | superadmin |
| --- | --- | --- | --- | --- | --- |
| Thấy tổ chức, thành viên | ✓ | ✓ | ✓ | | ✓ |
| Tìm, chat trên collection mức "trong tổ chức" | ✓ | ✓ | ✓ | | ✓ |
| Thấy collection riêng tư của tổ chức (bản nháp) | ✓ | ✓ | | | ✓ |
| Tạo, đổi tên, xoá collection; soạn nội dung; xuất bản | ✓ | ✓ | | | ✓ |
| Đổi riêng tư ↔ trong tổ chức | ✓ | ✓ | | | ✓ |
| Đặt, bỏ mức công khai | | | | | ✓ |
| Mời, gửi ngay | ✓ | ✓ | | | ✓ |
| Mời, chờ duyệt | | | ✓ | | |
| Duyệt, từ chối lời mời | ✓ | ✓ | | | ✓ |
| Thu hồi, gửi lại lời mời | ✓ | ✓ | người mời | | ✓ |
| Đổi vai trò, xoá thành viên | ✓ | | | | ✓ |
| Đổi tên, xoá tổ chức | ✓ | | | | ✓ |
| Xem nhật ký tổ chức | ✓ | ✓ | | | ✓ |
| Tự rời | ✓ khi còn owner khác | ✓ | ✓ | | |

Collection riêng tư của một người chỉ người đó và superadmin thấy. Collection công khai mọi người
đăng nhập thấy. Collection hệ thống luôn công khai, không ai đổi được mức hiển thị, và chỉ superadmin
sửa được; người khác nhận `403 SYSTEM_COLLECTION_READ_ONLY`.

#### 3.3 Dữ liệu

- `organizations`: `id`, `name` (1–100), `text_quota_bytes`, `collection_quota` (NULL là mặc định),
  `created_at`, `updated_at`.
- `organization_members`: khoá chính `(organization_id, user_id)`, `role`, `joined_at`; xoá theo tổ chức
  hoặc người dùng.
- `organization_invitations`: `email` chuẩn hoá, `role`, `invited_by`, `status` (`pending_approval`,
  `sent`, `accepted`, `declined`, `rejected`, `revoked`, `expired`), `token_hash` unique, `expires_at`,
  `decided_by`, `decided_at`. Unique index một phần: một lời mời `pending_approval` hoặc `sent` mỗi
  `(organization_id, email)`. Quá hạn được coi là `expired` khi đọc.
- `audit_events`: chỉ ghi thêm, ghi cùng transaction với thay đổi (port `Transaction` dùng chung). API trả
  `actor_name` và `subject_name` (tên hiển thị, email hoặc số điện thoại của tài khoản, đọc lúc xem; rỗng khi tài khoản
  không còn).
  Cột `actor_user_id`, `actor_was_superadmin`, `action`, `organization_id`, `subject_user_id`,
  `collection_id`, `details` JSON. Action trong `domain/audit/models.py`: tổ chức, thành viên, lời mời,
  collection (tạo, đổi tên, xoá, đổi mức hiển thị, xuất bản, quay lại bản trước), tài liệu, thuật ngữ,
  tên gọi dân gian, khoá và mở tài khoản, đổi hạn mức.
- `corpus.collections`: `owner_user_id` hoặc `owner_organization_id` (không cùng có giá trị; cả hai
  NULL là hệ thống), `visibility` (`private`, `organization`, `public`; `organization` chỉ khi chủ là tổ
  chức; hệ thống luôn `public`), `deleted_at`. `key` duy nhất toàn hệ thống; collection người dùng tạo
  có key `u-<8 hex>` hoặc `o-<8 hex>`, người dùng chỉ đặt `title`.

Migration: 0017 (tổ chức, lời mời, nhật ký, hạn mức), 0018 (chủ sở hữu collection, phạm vi hội thoại),
0019 (xoá mềm collection, bỏ FK cascade từ tổ chức).

#### 3.4 Lỗi

Tài nguyên không được thấy trả **404**, không lộ sự tồn tại. Thấy nhưng thiếu quyền trả
**403 `FORBIDDEN_ROLE`**. Mã riêng: `LAST_OWNER`, `ALREADY_MEMBER`, `INVITATION_ALREADY_OPEN`,
`INVITATION_EXPIRED`, `INVITATION_EMAIL_MISMATCH`, `INVITATION_NOT_FOUND`, `INVITATION_NOT_PENDING`
(nhận lần hai), `ORGANIZATION_NAME_INVALID`. Gửi thư lời mời có rate limit theo người mời và theo địa
chỉ nhận, `429` kèm `Retry-After`.

### 4. Tự nạp nội dung

#### 4.1 Luồng

1. Owner hoặc editor tạo collection (mặc định riêng tư).
2. Soạn tài liệu trong Tiptap (tiêu đề các cấp, đậm, nghiêng, danh sách, bảng) cùng tiêu đề, loại tài
   liệu, nguồn; hoặc tải lên `.md`, `.markdown`, `.txt` (UTF-8, tối đa 1 MB), nội dung mở trong trình
   soạn thảo để xem lại trước khi lưu. Không nhận `.docx`, PDF.
3. Lưu ghi Markdown vào `source_documents`. Thuật ngữ và tên gọi dân gian là hai bảng thêm, sửa, xoá
   dòng; `section_keys` của tên gọi dân gian chọn từ danh sách mục (`GET .../sections`).
4. **Xuất bản**: kiểm tra quyền và hạn mức, tạo `ingest_jobs`, giao cho `JobDispatcher`. Job dựng
   `KnowledgeBundle` bằng `build_bundle` (hàm thuần trong `domain/corpus/authoring.py`: chia Markdown
   theo tiêu đề ngoài code fence, đoạn văn và bảng thành block riêng, key mục xác định từ key tài liệu
   và đường dẫn tiêu đề) rồi chạy `import_bundle` với `publish=True`. Nội dung không đổi cho cùng
   `bundle_digest`, không tạo release mới.
5. Giao diện poll job và hiện tiến độ theo bước (`bundle`, `chunk`, `embed`, `index`, `publish`).
6. **Quay lại bản trước** dùng `rollback` sẵn có (`NO_EARLIER_RELEASE` khi không có bản trước).

Collection hệ thống không có `source_documents`; giao diện hiện ở dạng chỉ đọc.

#### 4.2 Job

- Port `JobDispatcher.enqueue(job_id)`, hai adapter chọn bằng `PHARMA_JOBS__DISPATCHER`:
  `inline` (production) chạy job ngay trong request xuất bản rồi mới trả lời, vì Vercel Function có
  thể bị đóng băng sau khi trả lời; `inprocess` (local, test) chạy trong task asyncio sau khi trả lời.
- Tối đa `max_attempts` (3) lần chạy, mọi lần trong cùng request nên `maxDuration` 300 giây của Vercel
  giới hạn tất cả. Job tự ghi lỗi; hết lần thì `failed` kèm lý do ngắn.
- Một collection chỉ có một job `queued` hoặc `running` (`PUBLISH_IN_PROGRESS`, 409). Job quá
  `stale_after_seconds` (330, dài hơn `maxDuration`) được coi là treo và lần xuất bản sau tiếp quản.
- Job idempotent: chạy lại tiếp tục release `building`, chunk đã có trong Qdrant được bỏ qua.

#### 4.3 Dữ liệu (schema `corpus`, migration 0020)

`source_documents` (`key` slug duy nhất trong collection, `title`, `kind`, `source_title`, `source_url`,
`markdown`, `char_count`, người và lúc tạo, sửa), `glossary_entries` (`term` duy nhất trong collection,
`case_sensitive`, mở rộng tiếng Việt, tiếng Anh, `aliases`, `category`), `colloquial_mappings` (`key`,
`aliases`, `visual_sign`, `product_names`, `section_keys`), `ingest_jobs` (`status` `queued`, `running`,
`ready`, `failed`; `step`; `progress`; `error`; `attempts`; `release_id`).

Xoá collection: ẩn ngay, xoá nội dung soạn (để hạn mức không còn tính và kho không phình), retire
release và gỡ point khỏi Qdrant; dòng mà hội thoại trích dẫn được giữ.

#### 4.4 Hạn mức

Mặc định trong `PHARMA_QUOTAS__*`: 200.000 ký tự mỗi tài liệu, 100 tài liệu mỗi collection,
1.000.000 byte chữ và 5 collection mỗi người dùng, 5.000.000 byte chữ và 20 collection mỗi tổ chức.
Superadmin ghi đè cho từng người dùng, tổ chức. Mức đã dùng là tổng `char_count` trong các collection
của chủ đó. Vượt thì `422 QUOTA_EXCEEDED` kèm mức đã dùng và hạn mức; `GET /collections/quota` cho
thanh "đã dùng x / y". Lý do chọn các mức: Qdrant Cloud Free 1 GB là nút thắt đầu tiên.

### 5. API

Tiền tố `/api/v1`, lỗi `application/problem+json`. Mọi route cần đăng nhập, trừ luồng auth công khai,
`GET /invitations/{token}`, `/health` và `/maintenance/daily` (cần `CRON_SECRET`).

| Nhóm | Route |
| --- | --- |
| Auth | `POST /auth/register`, `POST /auth/cookie/login`, `/auth/cookie/logout`, `POST /auth/email/verify/request`, `/auth/email/verify`, `POST /auth/password/forgot`, `/auth/password/reset`, `POST /auth/phone/request`, `/auth/phone/login`, `/auth/google/*`, `/auth/google/associate/*` |
| Tài khoản | `GET/PATCH /users/me`, `POST /account/email`, `/account/email/confirm`, `POST /account/phone`, `/account/phone/confirm`, `PUT /account/password`, `DELETE /account/oauth/google`, `GET/DELETE /account/sessions`, `DELETE /account/sessions/{id}`, `GET /account/audit` |
| Tổ chức | `GET/POST /organizations`, `GET/PATCH/DELETE /organizations/{id}`, `GET /organizations/{id}/members`, `PATCH/DELETE /organizations/{id}/members/{user_id}`, `POST /organizations/{id}/leave`, `GET /organizations/{id}/audit` |
| Lời mời | `GET/POST /organizations/{id}/invitations`, `POST .../{invitation_id}/approve`, `/reject`, `/revoke`, `/resend`; `GET /invitations/{token}`, `POST /invitations/{token}/accept`, `/decline` |
| Collection | `GET/POST /collections`, `GET /collections/quota`, `GET/PATCH/DELETE /collections/{id}`, `GET /collections/{id}/releases`, `POST /collections/{id}/publish`, `POST /collections/{id}/rollback`, `GET /ingest-jobs/{id}` |
| Nội dung | `GET/POST /collections/{id}/documents`, `POST .../documents/upload` (trả Markdown, chưa lưu), `GET/PUT/DELETE .../documents/{doc_id}`, `GET/PUT .../glossary`, `GET/PUT .../colloquial`, `GET .../sections` |
| Hội thoại | `PATCH /conversations/{id}` nhận `collection_ids`; request chat nhận `collection_ids` cho tin nhắn đầu của hội thoại mới |
| Admin | `GET /admin/users`, `PATCH /admin/users/{id}` (khoá, mở, hạn mức), `GET /admin/organizations`, `PATCH /admin/organizations/{id}` (hạn mức), `GET /admin/collections`, `GET /admin/ingest-jobs`, `GET /admin/users/{id}/conversations`, `GET /admin/conversations/{id}`, `GET /admin/audit` |
| Bảo trì | `GET /maintenance/daily` (không có trong OpenAPI): dọn phiên, mã, bucket hết hạn và gỡ collection đã xoá mềm, ngân sách 180 giây |

### 6. Frontend

Feature `auth`, `settings`, `organizations`, `collections`, `audit`, `admin`, `legal` (quy tắc chung của
frontend ở spec `frontend`). Route:

- Công khai: `/login`, `/register`, `/forgot-password`, `/auth/google/callback`,
  `/auth/google/link-callback`, `/invitations/:token`, `/privacy`, `/terms` (và bản `/en/...`,
  prerender).
- Sau đăng nhập: `/settings` (mục Tài khoản: email, số điện thoại, mật khẩu, Google, phiên),
  `/activity`, `/organizations`, `/organizations/:organizationId/:tab?` (Thành viên, Lời mời,
  Collection, Nhật ký; tab không có quyền thì ẩn), `/collections`, `/collections/:collectionId/:tab?`
  (Tài liệu, Thuật ngữ, Tên gọi dân gian, Bản phát hành, nút Xuất bản, hộp tiến độ),
  `/collections/:collectionId/documents/:documentId` (`new` để tạo), `/admin/:section?` (người không
  phải superadmin nhận 404).
- Ô nhập mã `input-otp` (dán cả mã, nút gửi lại đếm ngược theo `Retry-After`), ô số điện thoại
  `libphonenumber-js` mặc định `+84`. Tab số điện thoại ẩn khi `phone_sign_in_enabled` là false.
- Trang nhận lời mời hiện tên tổ chức, người mời, vai trò; chưa đăng nhập thì có Đăng nhập, Đăng ký kèm
  `next=`; sai email thì báo lời mời dành cho email nào, che bớt ký tự.
- Chat có nút **Nguồn** (combobox nhiều lựa chọn, nhóm Công khai, từng tổ chức, Của tôi, cùng "Tất cả
  nguồn tôi được thấy"), lưu optimistic.
- Trang quản trị theo block `dashboard-01`: thẻ số liệu (gồm số point Qdrant để biết sớm khi đầy),
  bảng Người dùng, Tổ chức, Collection, Job, Nhật ký. Thao tác của superadmin có nhãn "Quản trị viên".
- Mọi chuỗi có tiếng Việt và tiếng Anh; mã lỗi backend có khoá trong `errors.json`.

### 7. Triển khai và ra mắt

| Thành phần | Nơi chạy |
| --- | --- |
| Frontend SSR | Vercel project `vipharmind` (Root Directory `frontend`), `https://vipharmind.vercel.app`. Không dùng gói `@vercel/react-router` (preset làm hỏng build với React Router 8). Route `api/*` của React Router chuyển tiếp sang backend để cookie là first-party, kèm `API_PROXY_SECRET`. Cron trong `frontend/vercel.json` gọi `/api/v1/health` mỗi ngày để cluster Qdrant Free không tự tạm dừng |
| Backend | Vercel Function `vipharmind-api`, region `sin1`, Large Functions (đóng gói thư viện lúc build), `maxDuration` 300 giây (`backend/vercel.json`), khởi động lạnh khoảng 10 giây. Cron gọi `/api/v1/maintenance/daily` với `CRON_SECRET` |
| Postgres | Neon miễn phí, Singapore, DSN có pooler. DB mới dựng bằng migration |
| Vector | Qdrant Cloud Free (1 GB RAM), vector dày trên đĩa (`PHARMA_QDRANT__ON_DISK_VECTORS=true`) |
| Model | OpenRouter: Qwen3.5-9B tắt suy luận cho mọi role LLM, Qwen3-Embedding-8B 4096 chiều, Qwen3-Reranker-8B (bản Qwen3 reranker duy nhất OpenRouter phục vụ) qua `native_rerank` |
| Thư | Resend. Trước khi xác minh domain chỉ gửi được tới email chủ tài khoản Resend |
| SMS | Tắt (`PHARMA_SMS__PROVIDER=none`) |
| Google OAuth | Client Web trong project Google Cloud dùng chung `andimus`; tuỳ chọn |
| Secrets | Biến môi trường Vercel. Backend đẩy từ `backend/.env.production` bằng `devops/vercel/sync_env.py` (đẩy `PHARMA_*` rồi redeploy) |

Deploy: Vercel build cả hai project khi `main` đổi. Vercel không chạy migration, nên chạy
`uv run pharma-agent --env-file .env.production migrate` từ máy mình trước khi push. Không deploy backend
bằng `vercel deploy` từ máy vì CLI tải cả file `.env`. Corpus `formulary` nạp lần đầu từ máy mình bằng
`pharma-agent --env-file .env.production corpus import ... --publish`; corpus phải được nạp bằng đúng
model embedding mà backend production dùng. CLI nhận `--env-file` chung cho mọi lệnh.

Các bước chỉ chủ tài khoản làm được, trạng thái từng bước và đường scale nằm ở
[`docs/launch-checklist.md`](../../launch-checklist.md). Spec này không chép lại checklist.

Đường scale tóm tắt: Vercel Hobby chỉ hợp lệ khi phi thương mại (lên Pro), Qdrant 1 GB đầy trước Neon
0,5 GB, Resend Free 100 thư mỗi ngày. Đường lùi khỏi Vercel: Dockerfile của frontend và backend vẫn còn,
backend không giữ trạng thái.

### 8. Kiểm thử

| Lớp | Nội dung chính |
| --- | --- |
| domain | Bảng quyền phủ mọi ô; chuẩn hoá số điện thoại; `build_bundle` (không tiêu đề, chỉ có bảng, key ổn định, digest không đổi) |
| application (fake in-memory) | Mã hết hạn, đã dùng, sai 5 lần, mã mới huỷ mã cũ; quên mật khẩu không lộ tài khoản; cách đăng nhập cuối cùng; luôn còn một owner kể cả hai owner cùng rời; vòng đời lời mời; mỗi thao tác ghi sinh đúng sự kiện, thất bại không sinh; hạn mức; xuất bản song song chỉ tạo một job |
| Postgres | Migration lên, xuống; ràng buộc chủ sở hữu, mức hiển thị, email hoặc số điện thoại; nhật ký cùng transaction |
| API | Mỗi luồng qua HTTP, đọc mã từ hộp thư giả; không thấy 404, thiếu quyền 403; người ngoài gọi route tổ chức đều 404 |
| retrieval (Qdrant thật) | A không nhận chunk từ collection riêng tư của B; rời tổ chức thì lượt sau không còn thấy; thu hẹp phạm vi chỉ trả collection đã chọn |
| frontend | Vitest browser + MSW cho form, nút Nguồn, ẩn tab theo vai trò, trình soạn Markdown, trang admin |
| e2e (Playwright) | `auth`, `account`, `settings`, `organizations`, `collections`, `admin`, `public`; server e2e dùng hộp thư trong bộ nhớ |

### 9. Ngoài phạm vi

- Xác thực hai lớp, đăng nhập GitHub, CAPTCHA cho bước gửi SMS.
- Nhà cung cấp SMS thật (bật lại bằng cấu hình khi có).
- Nhận `.docx`, PDF.
- Chuyển collection giữa chủ sở hữu; chia sẻ collection riêng tư cho từng người; quy trình xin công
  khai (superadmin tự đặt).
- Smoke test sau deploy trong GitHub Actions: repo không còn workflow CI (xem Lịch sử quyết định).

### 10. Lịch sử quyết định

Nguồn đọc bằng `git -C <repo> show <sha>:<path>`. Spec, plan đã xoá ở `2f0bc2e`; bản cuối nằm ở commit
cha `d71e192`.

| Ngày | Quyết định | Thay cho | Lý do | Nguồn |
| --- | --- | --- | --- | --- |
| 2026-10-10 | Luồng tài khoản OTP 6 số trên fastapi-users, ba cách đăng nhập một tài khoản | Xác minh bằng link của fastapi-users; `associate_by_email=True` liên kết cả email chưa xác minh | Link dài, khó dùng trên điện thoại; liên kết email chưa xác minh cho phép chiếm tài khoản | `d71e192:docs/superpowers/specs/2026-10-10-account-flows-design.md` |
| 2026-10-10 | Plan account-flows (17 task, migration 0013) đã chạy xong, bỏ | | Kết quả đã nằm trong mã (commit `7b9a88d`…`81d75d5`) | `d71e192:docs/superpowers/plans/2026-10-10-account-flows.md` |
| 2026-10-10 | `/users/me` trả `AccountView` từ router riêng; bỏ route admin `/users/{id}` của fastapi-users | `UserRead` của fastapi-users | `UserRead` không cho email NULL | plan account-flows, mục "Điều chỉnh so với spec" |
| 2026-10-10 | Xác minh email cần mật khẩu tài khoản | Chỉ cần mã | Chủ hộp thư chiếm tài khoản người khác đăng ký bằng địa chỉ của họ | commit `81d75d5` |
| 2026-10-10 | Gộp tổ chức (mảng 3), tự nạp nội dung (mảng 4), ra mắt (mảng 5) vào một spec | Spec riêng cho tổ chức và phân quyền | Ba phần dùng chung dữ liệu collection và hạn mức | `c378004:docs/superpowers/specs/2026-10-10-organizations-access-design.md`; commit `06d4b6e` |
| 2026-10-10 | Tách migration thành 0016–0020 | Một migration 0016 | Mỗi lớp có commit xanh với test schema khớp model | `d71e192:docs/superpowers/plans/2026-10-10-product-launch.md` |
| 2026-10-10 | Plan product-launch (lớp A–G) đã chạy xong, bỏ | | Đánh dấu xong ở `dc527c3`; mã có đủ | `d71e192:docs/superpowers/plans/2026-10-10-product-launch.md` |
| 2026-10-10 | Giao diện chỉ dùng shadcn core và block `dashboard-01` | Widget tự dựng, AI Elements | Một nguồn component; chi tiết ở spec frontend | `d71e192:docs/superpowers/specs/2026-10-10-product-launch-design.md` §8.1 |
| 2026-10-11 | Xoá mềm collection; tổ chức không cascade vào collection | Xoá cascade theo tổ chức | Chunk đã trích dẫn phải còn | migration `0019_collection_soft_delete.py`; commit `46938a2` |
| 2026-10-11 | Embedding production Qwen3-Embedding-8B 4096 chiều, vector trên đĩa | Qwen3-Embedding-4B 2560 chiều (bản đã đánh giá) | Chủ dự án chọn; Qdrant Free chỉ 1 GB RAM | commit `d621b01` |
| 2026-10-11 → 10-12 | Backend chạy trên Vercel Function | Cloud Run + Cloud Tasks (10-10), rồi Render Free (10-11) | Google Cloud bắt nạp trước; Render Free ngủ sau 15 phút và chặn SMTP; Vercel miễn phí, không ngủ | commit `2fbc098`, `b43d1fc`, `a917d83`, `c2fb2ad` |
| 2026-10-11 | Bỏ workflow GitHub Actions deploy Cloud Run và smoke test | `.github/workflows/deploy-backend.yml` | Rời Cloud Run; Vercel tự build khi push | thêm ở `2fbc098`, xoá ở `b43d1fc` |
| 2026-10-12 | Resend là nhà cung cấp thư duy nhất | SMTP (aiosmtplib), rồi Gmail API | Render chặn cổng SMTP; Gmail API bị bỏ sau một ngày, Resend gửi qua HTTPS | commit `0a6b1f0`, `a43716f`, `c6a4cf3` |
| 2026-10-13 | Bỏ endpoint `/internal/ingest-jobs/{id}/run`, token nội bộ, JWT bearer login; thêm cron bảo trì hằng ngày; `stale_after_seconds` thay `dispatch_deadline_seconds` | Cloud Tasks gọi endpoint nội bộ; khoá collection 25 phút khi job bị cắt | Không còn Cloud Tasks; JWT bỏ qua thu hồi phiên | commit `99981a0` |
| 2026-10-16 | Model production đi qua OpenRouter; reranker Qwen3-Reranker-8B | DeepInfra (LLM, embedding, adapter rerank `deepinfra`), Qwen3-Reranker-4B | Gom về một gateway; OpenRouter chỉ phục vụ bản 8B | commit `3eb0eb4`, `8318bf7` |

### 11. Liên kết

- `2026-11-15-product-design.md`: chat, `ReleaseScope`, API cho web nói chung.
- `2026-11-15-product-design.md`: `import_bundle`, release, chunk, embedding, migration
  0016 và 0021.
- `2026-11-15-product-design.md`: quy tắc shadcn, i18n, cấu trúc feature.
- `docs/engineering-guide.md`: luật import một chiều.
- `docs/launch-checklist.md`: việc chủ tài khoản làm và trạng thái production.

## Phần B. Backend agent dược và API cho web

> Phần về ReAct, SystemOne, `PipelineOptions` và chế độ retrieval được thay bởi 2026-12-09-lab-production-split-design.md.

Ngày: 2026-11-15. Trạng thái: thiết kế hiện hành, mô tả đúng mã của nhánh `v2.0.0` (commit `9732e8e`).
Gộp và thay cho các spec, plan cũ liệt kê ở mục 9.

### 1. Mục tiêu và phạm vi

Backend `backend/` (package `pharma_agent`) là một service FastAPI trả lời câu hỏi về thuốc bằng
tiếng Việt, dựa trên corpus Dược thư Quốc gia Việt Nam, tờ hướng dẫn sử dụng và các collection do
người dùng hay tổ chức xuất bản. Spec này phủ:

- vòng lặp agent của một lượt hỏi đáp (guard, rephrase, search, judge, refine, answer) và biến thể
  ReAct dùng cho đánh giá;
- lớp LLM (vai trò, endpoint, decision model) và cách agent gọi retrieval;
- hội thoại, bộ nhớ, lưu một lượt, citation, feedback;
- API web cho chat: stream, lịch sử, phân trang, lỗi, OpenAPI; observability; CLI của agent;
- cách kiểm thử phần trên, gồm server E2E cho Playwright.

Phần sau thuộc spec khác, ở đây chỉ nhắc một câu:

- corpus, knowledge bundle, chunking, import, release, embedding và reranker:
  [corpus-data-pipeline](2026-11-15-product-design.md);
- tài khoản, phiên đăng nhập, Google OAuth, tổ chức, collection, phân quyền, quota, triển khai:
  [product-accounts-orgs](2026-11-15-product-design.md);
- quy tắc phân tầng, import-linter, vị trí test: [engineering-guide](../../engineering-guide.md);
- giao diện web: [frontend](2026-11-15-product-design.md);
- benchmark, golden, harness đánh giá e2e: [evaluation](2026-11-15-evaluation-design.md);
- lý do nghiên cứu của decision model, refine theo độ tin cậy và ReAct (bài mở rộng):
  [evaluation §3.9](2026-11-15-evaluation-design.md).

### 2. Ràng buộc đã chốt

| Chủ đề | Quyết định |
| --- | --- |
| Người dùng | Người dân và dược sĩ, nhân viên y tế. Rephrase nhận diện `audience`; audience chỉ đổi cách diễn đạt, không bỏ dữ kiện nào có trong tài liệu |
| Giọng trả lời | Trả lời thẳng, có trích dẫn, **không** có disclaimer kiểu "hỏi ý kiến bác sĩ". `DISCLAIMER_PHRASES` trong `domain/agent/prompts.py` là danh sách cụm cấm, test prompt kiểm mọi prompt |
| Orchestration | LangGraph 1.2, graph biên dịch một lần, không checkpointer |
| Kiểu vòng lặp | Agentic RAG workflow với structured output (retrieve, judge, refine), không function calling. Biến thể ReAct chỉ dùng trong đánh giá |
| LLM | OpenAI SDK, **Chat Completions API** (không Responses API) để đổi được sang server tương thích OpenAI bất kỳ (OpenRouter, vLLM, llama.cpp, cli-proxy-api). Mỗi vai trò có endpoint riêng |
| Model | Không có model mặc định trong mã: thiếu `model` cho một vai trò thì báo lỗi ngay. Mọi bước LLM phải chạy được trên model rẻ, nhỏ |
| Guardrail | Regex rồi LLM nhỏ hoặc decision model, fail-open |
| Bộ nhớ | Tóm tắt cuốn chiếu cộng N lượt gần nhất, lưu trong bảng của chính backend |
| Stream | AI SDK UI Message Stream v1 trên SSE |
| Lỗi HTTP | RFC 9457 Problem Details, client phân biệt theo `code` |
| Observability | Langfuse 4.x, bật khi có khóa |
| Tính năng sản phẩm "Skills" | Không có. Đã gỡ hẳn ngày 2026-09-16 (mục 9) |

Stack: Python ≥ 3.12, uv, FastAPI ≥ 0.141 (SSE dùng `fastapi.sse`), LangGraph 1.2, langchain và
langchain-openai 1.x (chỉ cho ReAct và callback Langfuse), openai 3.x, typesafe-sdk (decision model),
qdrant-client 1.19, SQLAlchemy 2 async trên psycopg 3, Alembic, fastapi-users 15, starlette-csrf,
pydantic-settings, typer, langfuse 4.x; test bằng pytest, respx, testcontainers.

### 3. Bố cục

```text
backend/src/pharma_agent/
  domain/        agent/ (AgentRun, budget, actions, prompts, decisions, react, citations)
                 llm/ (ChatMessage, LlmUsage, LlmRole, LlmPort, DecisionPort)
                 guardrail/ retrieval/ conversation/ feedback/ shared/ + corpus, account, access, ...
  application/   chat/ (graph, react_graph, react_agent, nodes, routing, state, context, runner, service)
                 conversation/ (service, ui_message, citations) memory/ feedback/ progress.py
                 pagination.py tracing.py errors.py
  infrastructure/ llm/ (openai_adapter, systemone_adapter, agent_model) retrieval/ persistence/postgres/
                 observability/ (langfuse_tracing, langfuse_retrieval) composition.py container.py settings.py
  api/           app.py routers/ ui_stream.py problems.py errors.py openapi.py csrf.py schemas.py
  cli.py
backend/tests/   domain/ application/ api/ contract/ e2e/ infrastructure/ ...
```

Chiều phụ thuộc `api → infrastructure → application → domain`, domain không import framework.
Luật này do import-linter cưỡng chế (khai báo trong `backend/pyproject.toml`), chi tiết ở
[engineering-guide](../../engineering-guide.md). Node của graph là hàm mỏng: đọc
`AgentRun` từ state, gọi domain, phát sự kiện tiến độ.

`infrastructure/composition.py::build_application(settings, *, tracer, database, llm, embedder,
decision, agent_model)` là composition root của agent. Các tham số tùy chọn cho phép tiêm adapter
giả (server E2E, harness đánh giá); đó là dependency injection, không phải cờ "chế độ giả".
`infrastructure/container.py` dựng `Container` cho API: chỉ bật chat khi LLM đã cấu hình hoặc có
`llm` được tiêm.

### 4. Agent

#### 4.1 `AgentRun` (`domain/agent/run.py`)

Aggregate cho một lượt. Giữ câu hỏi gốc, `standalone_query`, `audience`, `intent`, `subjects`,
`asked_intents`, `limits: BudgetLimits`, `usage: BudgetUsage`, `evidence: EvidenceSet`,
`actions: ActionLog`, `guard_verdict`, `plan`, `status`, `error_code`, `partial_reason`, và
`react: ReactStats | None` cho lượt ReAct.

`BudgetLimits` mặc định (`domain/agent/budget.py`, đổi qua `PHARMA_BUDGET__*`):

| Trường | Giá trị |
| --- | --- |
| `max_search_rounds` | 3 |
| `max_llm_calls` | 10 |
| `max_tokens` | 40.000 |
| `max_evidence_chars` | 60.000 |
| `deadline_seconds` | 90 |

Máy trạng thái `allowed_steps()`:

- run đã kết thúc: rỗng; guard chặn hoặc ngoài phạm vi, hay intent không phải `pharma_question`:
  chỉ `ANSWER`;
- chưa search: `SEARCH`; sau `SEARCH`: `JUDGE`;
- sau `JUDGE = answer`: `ANSWER`; sau `JUDGE = search_more`: `REFINE` nếu
  `search_rounds < max_search_rounds` và còn ít nhất 2 lời gọi LLM, ngược lại `ANSWER`;
- sau `REFINE`: `SEARCH` nếu có query mới (outcome `ok`), ngược lại `ANSWER`.

Quy tắc khác:

- `can_afford_rephrase()`: chỉ rephrase khi `llm_calls + 3 ≤ max_llm_calls` (`RESERVED_CALLS = 3`:
  judge, answer và một dự phòng).
- `charge(usage)` cộng lời gọi và token; vượt ngân sách thì raise `BudgetExhausted`, node bắt lỗi
  và ép sang trả lời.
- `record_refine` bỏ query trùng (chuẩn hóa) với query đã dùng; không còn query mới thì
  `partial_reason = refine_duplicate`.
- `decide_answer()` trả `AnswerPlan(mode, partial)`, `mode ∈ {grounded, no_retrieval, abstain,
  blocked, redirect}`; `partial = True` khi judge chưa nói `answer` hoặc có `partial_reason`
  (judge lỗi, refine lỗi hay trùng, hết ngân sách).
- `submit_plan` với `grounded` mà không có evidence thì raise `EvidenceRequired`.
- `RunStatus`: `running, completed, partial, abstained, blocked, redirected, error, timeout`.
- `ErrorCode`: `REPHRASE_FAILED, SEARCH_FAILED, JUDGE_FAILED, REFINE_FAILED, ANSWER_FAILED,
  BUDGET_EXHAUSTED, DEADLINE_EXCEEDED, EVIDENCE_REQUIRED, INTERNAL`.

#### 4.2 Graph workflow (`application/chat/graph.py`), dùng cho sản phẩm

```text
START → guard ─(chặn / ngoài phạm vi)─────────────► answer[blocked | redirect] → END
          ▼ (cho qua)
       rephrase ─(smalltalk | meta)───────────────► answer[no_retrieval] → END
          ▼ (pharma_question)
        search → judge ─(answer)──────────────────► answer[grounded] → END
          ▲         │ (search_more, còn vòng và lời gọi)
          └─ refine ◄┘        hết vòng, hết ngân sách, refine trùng → answer[grounded partial | abstain]
   node nào làm run chuyển sang error/timeout ─────► fallback → END
```

Routing (`routing.py`) là hàm thuần đọc `run.status` và `run.allowed_steps()`. State
`ChatTurnState(run, pending_queries, last_gaps, answer_text, context_text, citations, react)`.
Phụ thuộc của lượt đi qua runtime context `TurnContext(deps: TurnDeps, conversation, pipeline:
PipelineOptions, scope: ReleaseScope | None)`, không nằm trong state.

| Node | Vai trò LLM | Việc | Khi lỗi |
| --- | --- | --- | --- |
| guard | `guardrail` hoặc decision model | Regex trước (prompt injection, jailbreak, lộ dữ liệu, bypass); trúng thì chặn. Sau đó LLM trả `LlmGuardVerdict(is_attack, in_scope, reason)`, hoặc decision model trả xác suất cho `is_attack`, `is_about_medicines`, `is_smalltalk_or_meta` và 17 câu `asks_<intent>` | Fail-open: cho qua, ghi `llm_failed` |
| rephrase | `rephrase` | Từ tóm tắt, tối đa 4 lượt gần nhất (≤ 4.000 ký tự) và câu hỏi, sinh `RephraseResult` (standalone query, audience, language, intent, subjects) | Lỗi hoặc không đủ ngân sách: giữ câu gốc, intent `pharma_question` |
| search | không | Vòng đầu tìm `standalone_query`, các vòng sau tìm `pending_queries` của refine. Gọi `RetrievalService.search` (4.4) rồi `run.record_search` | Lỗi: ghi action lỗi, judge với evidence đang có |
| judge | `judge` hoặc decision model | LLM: `JudgeDecision(decision, gaps, reason, confidence)` từ `EvidenceSet.summary_view()`. Decision model: `covers_<intent>` cho mỗi intent đã hỏi, `sufficient_overall`, `evidence_conflict`, `wrong_drug` trên evidence đã pack, ánh xạ về `JudgeDecision` với ngưỡng τ | Lỗi hoặc hết ngân sách: ghi `answer` kèm `failed`, lượt thành partial |
| refine | `refine` hoặc không | `llm`: LLM sinh 1–3 query từ gaps và term hints. `template`: `"<subject> <cụm intent>"` cho mỗi intent chưa phủ, không gọi LLM | Lỗi hoặc toàn query trùng: sang answer, partial |
| answer | `answer` (stream) | Prompt theo mode; câu hỏi gốc của người dùng luôn có mặt, kèm bản rephrase khi khác; evidence đánh số `[n]` từ `EvidenceSet.pack(max_evidence_chars)`; `CitationSanitizer` lọc marker trên luồng delta | Ngoại lệ: run `error`, đi fallback |
| fallback | không | Text tiếng Việt cố định theo status (`error` hoặc `timeout`), không gọi LLM | Không thể lỗi |

Mỗi node bọc decorator `guarded(code)`: ngoại lệ không lường trước làm run `fail(code)` để routing
đưa sang fallback.

`PipelineOptions` (`context.py`) bật tắt các bước: `rephrase`, `judge_refine`, `guard`,
`history_query` (vòng đầu tìm cả các câu hỏi trước), `refine_threshold: float | None` (τ; `None`
giữ quyết định phân loại của judge, τ ≥ 1 luôn refine tới hết vòng), `refine_mode: "llm" |
"template"`. Chỉ mã mới truyền được `PipelineOptions`; API luôn chạy đủ mặc định. Harness đánh giá
dùng chúng cho ablation.

Decision model chỉ phục vụ vai `guardrail` và `judge`, bật khi endpoint của vai đó có
`provider = "systemone"` (4.3). Bộ câu hỏi đóng băng, 17 intent và bảng cụm intent cho template
refine nằm trong `domain/agent/decisions.py`. Nếu guard không hỏi intent bằng decision model, judge
tự hỏi một lần ở vòng đầu.

#### 4.3 Graph ReAct (`application/chat/react_graph.py`), chỉ cho đánh giá

`guard → agent → finalize`, dùng lại node `answer` cho lượt bị chặn và `fallback` cho lỗi. Node
`agent` dựng mỗi lượt một `langchain.agents.create_agent` trên `TurnDeps.agent_model` (ChatOpenAI
của vai `agent`) với đúng một tool chỉ đọc `search_corpus(query)` trả tối đa 5 chunk. Middleware
`ReactBudget` giữ luật miền: tối đa `MAX_TOOL_ROUNDS = 6` vòng tool, cùng `max_llm_calls`,
`max_tokens`, `max_evidence_chars` và deadline như workflow; hết vòng hay hết ngân sách thì gọi
lần cuối với `tool_choice="none"`; tool call sai định dạng nhận `Error: ...`; query trùng trả lại
kết quả cũ. Các tool call của một phản hồi gộp thành một vòng search. `finalize` đánh số và lọc
citation như workflow. Cả hai graph chạy với `recursion_limit = 64` làm lưới an toàn.

`build_application` luôn dựng runner với graph workflow; chỉ harness của `pharma-lab` gọi
`build_react_graph()`.

#### 4.4 Retrieval nhìn từ agent

Agent chỉ biết port của domain. `RetrievalService.search(queries, *, rerank_query, known_scores,
scope) -> SearchResult`: tìm mọi query (hybrid dense + BM25 qua RRF trên Qdrant), gom ứng viên xoay
vòng theo thứ hạng tới `rerank.max_candidates`, dùng lại điểm rerank đã có trong lượt
(`known_scores`), rerank theo `rerank_query`, giữ `rerank.top_n` chunk. Rerank lỗi thì giữ thứ tự RRF.
`SearchResult` mang thời gian retrieval và rerank. Chunk là đúng văn bản LLM đọc, không còn bước
hydrate.

`EvidenceSet` (`domain/retrieval/evidence.py`) gộp hit theo chunk, giữ điểm rerank cao nhất,
`pack(max_chars)` xếp theo điểm rerank xuyên vòng và bỏ nguyên chunk điểm thấp nhất khi vượt ngân
sách, không bao giờ cắt giữa chunk. `summary_view()` (snippet 300 ký tự) cho judge LLM,
`context_view()` cho answer.

Tham số mặc định của agent (`RetrievalSettings`): `mode = hybrid`, `prefetch_k = 50`, `rrf_k = 2`,
`candidate_k = 20`, `rerank.top_n = 5`, `rerank.max_candidates = 40`, `max_concurrent_searches = 3`.

`scope`: lượt chat qua API chỉ tìm trong collection mà người dùng được xem, thu hẹp theo
`collection_ids` của hội thoại (`ScopeResolver`, quy tắc thấy collection thuộc
[product-accounts-orgs](2026-11-15-product-design.md)). Lượt không có người dùng (CLI,
harness) dùng `retrieval.collections` (mặc định `["formulary"]`). Embedding, reranker, payload Qdrant
và chunker: [corpus-data-pipeline](2026-11-15-product-design.md).

#### 4.5 Chạy một lượt (`application/chat/runner.py`)

`ChatTurnRunner.start(...)` trả `ChatTurnExecution`. Graph chạy trong task riêng dưới
`asyncio.timeout(deadline_seconds)` và đẩy `ProgressEvent` vào queue; consumer (SSE) ngắt kết nối
thì task bị hủy và lượt không được lưu. Timeout chuyển run sang `timeout`, ngoại lệ chuyển sang
`error` với `INTERNAL`; cả hai phát text fallback rồi `done`.

Sự kiện công khai (`application/progress.py`), không lộ tên node, prompt hay suy luận:
`conversation`, `phase` (`guarding, understanding, searching (kèm round), reading, answering`),
`evidence`, `token`, `citations`, `done`.

Chi phí điển hình của lượt grounded một vòng: guard 1, rephrase 1, judge 1, answer 1 lời gọi LLM.
Với decision model ở judge và refine `template`, vòng judge-refine không tốn lời gọi LLM nào.

### 5. Lớp LLM

- Port: `LlmPort.structured(role, messages, schema) -> (T, LlmUsage)` và
  `LlmPort.stream(role, messages) -> AsyncIterator[StreamDelta]`; `DecisionPort.decide(role, state,
  questions) -> Decision` (xác suất trong [0, 1], giữ phản hồi thô và request id).
- `LlmRole`: `guardrail, rephrase, judge, refine, answer, summarizer, agent`.
- `OpenAiLlmAdapter`: `chat.completions.parse(response_format=schema)` cho structured,
  `chat.completions.create(stream=True)` có usage cho stream. Mọi lỗi model, gồm JSON sai shape,
  phản hồi không có `choices`, timeout, đều thành `LlmError` để các bước fail-open hoạt động.
  `LlmUsage` đếm cả reasoning token khi server báo.
- `SystemOneAdapter`: decision model qua SDK TypeSafe (`POST /v1/systemone`, đi qua OpenRouter),
  timeout riêng 10 giây mỗi request và 30 giây cả retry, xa dưới deadline 90 giây để guard và judge
  còn fail-open được.
- `agent_chat_model`: `ChatOpenAI` cho vai `agent`, cùng timeout, retry và trường endpoint.

Settings (`PHARMA_` prefix, `__` lồng nhau, đọc `.env`):

```text
llm.default / llm.roles.<role>: provider (openai | systemone), base_url, api_key, model,
    reasoning_effort, extra_body, max_output_tokens, max_tokens_param   # role thiếu trường thì lấy default
llm.timeout_seconds=60, llm.max_retries=2, llm.decision_timeout_seconds=10, llm.decision_total_seconds=30
retrieval.*, qdrant.*, budget.*, memory.*, langfuse.*, postgres.dsn, api.*, auth.* (spec tài khoản)
```

`reasoning_effort`, `extra_body` và `max_output_tokens` chỉ gửi khi được đặt, vì nhiều server tương
thích OpenAI từ chối các trường lạ. Thiếu khóa LLM thì chat tắt (`/chat*` trả 503
`AGENT_UNAVAILABLE`), các API khác vẫn chạy.

### 6. Hội thoại, bộ nhớ, lưu trữ

#### 6.1 Một lượt trong hội thoại (`application/chat/service.py`)

`ChatService.open_turn(user_id, message, conversation_id, collection_ids)`:

1. Không có `conversation_id`: tạo hội thoại mới, tiêu đề lấy từ tin nhắn đầu, lưu
   `collection_ids` nếu có. Có `conversation_id`: nạp hội thoại của chính người dùng (không thấy
   thì 404), đặt tiêu đề từ tin nhắn đầu nếu tiêu đề vẫn là mặc định, dựng context từ tóm tắt và
   `memory.context_turns = 4` lượt gần nhất trong `memory.context_chars = 4.000` ký tự; lượt
   `blocked`, `error`, `timeout` bị loại.
2. Giải `scope` từ quyền của người dùng và `collection_ids` của hội thoại.
3. Sinh sẵn `user_message_id` và `assistant_message_id`, rồi khởi chạy runner.

`ChatSession.events()` phát `conversation` trước, chuyển tiếp sự kiện của runner, và khi gặp
`done` thì lưu lượt: `append_turn` ghi tin nhắn người dùng, tin nhắn trợ lý và citation trong một
transaction. Lưu lỗi thì log và `done` mang `persisted = false` (không có sự kiện lỗi sau `done`).

#### 6.2 Tóm tắt cuốn chiếu (`application/memory/summarize.py`)

Sau mỗi lượt, API thêm background task `summarize_quietly`. Khi số lượt chưa tóm tắt đạt
`memory.summary_every_turns = 2`, vai `summarizer` nhận tóm tắt cũ cộng các lượt mới (bỏ lượt
blocked, error, timeout) và trả tóm tắt tối đa `memory.summary_max_chars = 1.500` ký tự. Lỗi chỉ được
log.

#### 6.3 Bảng Postgres của phần này

| Bảng | Cột chính |
| --- | --- |
| `conversations` | `id, user_id, title (≤ 80), summary, turn_count, summarized_turns, collection_ids uuid[] NULL, created_at, updated_at`; index `(user_id, updated_at, id)` |
| `messages` | `id, conversation_id, role (user \| assistant), content, status, usage jsonb, run_id, created_at`; index `(conversation_id, created_at, id)` |
| `message_citations` | PK `(message_id, index)`, `chunk_version_id` FK `corpus.chunk_versions` RESTRICT, `release_id` FK `corpus.releases` RESTRICT |
| `feedback` | `feedback_id, user_id, message_id, rating (up \| down), note, created_at`; duy nhất `(user_id, message_id)` |

Citation trỏ vào chunk version bất biến của corpus nên không chép text. Không có bảng checkpoint
LangGraph, bảng audit retrieval hay cột `messages.phases`, `messages.citations`: chúng đã bị bỏ vì
chỉ ghi mà không ai đọc (mục 9). Migration Alembic nằm trong
`infrastructure/persistence/postgres/migrations/versions/` (hiện tới `0021`).

### 7. API cho web

Tất cả dưới `/api/v1`, yêu cầu phiên đăng nhập trừ `/health` và `/maintenance/daily`. Trình duyệt
dùng cookie HttpOnly `pharma_session` cùng origin, mọi request không an toàn mang cookie đó phải có
header `x-csrftoken` (starlette-csrf); chi tiết ở
[product-accounts-orgs](2026-11-15-product-design.md). Truy cập tài nguyên của người
khác trả 404.

| Method, path | Body, query | Trả về |
| --- | --- | --- |
| `POST /chat/stream` | `ChatRequest {message (1–4000), conversation_id?, collection_ids?}` | UI Message Stream v1 (7.1) |
| `POST /chat` | như trên | `ChatTurnResult {conversation_id, message_id, run_id, status, content, citations, phases, usage, created_at, persisted}` |
| `POST /conversations` | | 201 `ConversationView`, tiêu đề mặc định |
| `GET /conversations` | `?limit=20 (≤ 100)&cursor` | `{items, next_cursor}`, sắp `(updated_at desc, id desc)`, bỏ hội thoại chưa có lượt nào |
| `GET /conversations/{id}` | | `ConversationView` |
| `PATCH /conversations/{id}` | `{title?, collection_ids?}` (`null` là mọi nguồn) | `ConversationView` |
| `DELETE /conversations/{id}` | | 204 |
| `GET /conversations/{id}/messages` | `?limit=30 (≤ 100)&cursor` | `{items: UIMessage[], next_cursor}`; trang đầu là tin mới nhất, trong trang xếp cũ → mới |
| `GET /messages/{id}/citations/{index}` | | `CitationDetail {index, source, document_title, section, start_page, end_page, is_current, text}`; không có hoặc không có quyền: 404 `CITATION_NOT_FOUND` |
| `POST /messages/{id}/feedback` | `{rating: up \| down, note ≤ 2000}` | 201 `FeedbackView`, đồng thời ghi score Langfuse |
| `GET /health` | | `{status, agent, checks, reasons, phone_sign_in_enabled, google_sign_in_enabled}`; 503 khi có check hỏng (ví dụ `corpus: CORPUS_NOT_READY`) |

Các route tài khoản, tổ chức, collection, tài liệu, job, admin và maintenance thuộc spec
[product-accounts-orgs](2026-11-15-product-design.md).

#### 7.1 Stream

`POST /chat/stream` mở lượt trước khi stream bắt đầu, nên lỗi lúc mở (401, 404, 422, 503) vẫn là
problem+json. Response `text/event-stream`, header `x-vercel-ai-ui-message-stream: v1`, mỗi chunk
một dòng `data: {json}`, kết thúc `data: [DONE]`. Encoder thuần `api/ui_stream.py`
(`UIMessageStreamEncoder`) chuyển `ProgressEvent` thành chunk; domain không biết AI SDK.

| Sự kiện | Chunk |
| --- | --- |
| `conversation` | `start {messageId}` rồi `data-conversation {id, title}` (transient) |
| `phase` | `data-phase` với `id = "phase"` (client cập nhật tại chỗ), `data {phase, round?}` |
| `evidence` | `data-evidence` với `id = "evidence"`, `items: [EvidenceItem {index, source, title, section, startPage, endPage, snippet}]` |
| `token` | `text-start` ở token đầu, rồi `text-delta` |
| `citations` | `text-end` rồi mỗi citation một `source-document` (`sourceId = chunk_version_id`, `providerMetadata.pharma {index, source, title, section, startPage, endPage, snippet, isCurrent}`) |
| `done` | `finish {finishReason, messageMetadata {status, createdAt, errorCode, usage, runId, persisted}}`; `finishReason = "error"` khi status là `error` hoặc `timeout`, còn lại `"stop"` |

Bảo đảm có test: mỗi `[n]` trong text có đúng một `source-document` cùng index; mỗi
`source-document` được nhắc ít nhất một lần; marker không bị cắt giữa hai `text-delta`.

#### 7.2 Lịch sử dạng `UIMessage`

`application/conversation/ui_message.py` giữ model camelCase dùng chung cho stream và lịch sử, và
một hàm dựng `source-document` duy nhất. Tin nhắn người dùng chỉ có part `text`; tin nhắn trợ lý có
`text` và các `source-document`. `metadata = {status, createdAt, feedback?}`; `isCurrent = false`
khi release của citation không còn hiện hành. Phase và evidence không có trong lịch sử.

#### 7.3 Phân trang, lỗi, OpenAPI

- Cursor là base64url không padding của JSON `{"t": <ISO timestamp UTC>, "id": <id>}`, keyset theo
  `(timestamp, id)`. Cursor hỏng trả 422 `INVALID_CURSOR`.
- Mọi lỗi là `application/problem+json`: `{type: "urn:pharma-agent:problem:<slug>", title, status,
  detail, code, errors?}`; `errors` chỉ có ở 422 (`VALIDATION_ERROR`). Lỗi application dùng `code`
  của nó (`CONVERSATION_NOT_FOUND`, `MESSAGE_NOT_FOUND`, `CITATION_NOT_FOUND`, `INVALID_CURSOR`,
  `AGENT_UNAVAILABLE`...), lỗi fastapi-users đưa mã chuỗi vào `code`, CSRF là `CSRF_FAILED`, 401 là
  `UNAUTHORIZED`.
- `operationId` là tên route (`generate_unique_id_function`), có test bảo đảm duy nhất. Lệnh
  `pharma-agent export-openapi --output <path>` ghi schema không cần chạy server; frontend commit
  `frontend/openapi.json` và sinh client bằng orval. Model stream (`PharmaDataParts`, `UIMessage`,
  `MessageMetadata`, `EvidenceItem`, `CitationDetail`, `Problem`) nằm trong `components`.

### 8. Observability, CLI, kiểm thử

**Langfuse** (`infrastructure/observability/`): mỗi lượt là một trace (session là hội thoại, kèm
`user_id`, `run_id`), span cho node qua `CallbackHandler` của LangChain truyền vào config của
graph, generation của OpenAI tự động qua integration `langfuse.openai`, observation riêng cho
rerank. Feedback thành score trên trace của tin nhắn. Không có khóa thì dùng `NullTracing`.

**CLI** `pharma-agent` (`cli.py`), phần của agent và API: `ask "<câu hỏi>" [--json]` (chạy một
lượt, in tiến độ và trích dẫn), `check` (kiểm cấu hình và kết nối), `serve`, `migrate [revision]`,
`export-openapi`, `cleanup-sessions`. Nhóm lệnh `corpus` và `superadmin` thuộc spec corpus và spec
tài khoản.

**Kiểm thử**:

- domain: `AgentRun` (máy trạng thái, dự trữ lời gọi, `EvidenceRequired`, ngân sách),
  `EvidenceSet.pack`, `CitationSanitizer` (marker bị cắt giữa delta, index sai, marker gộp "[1, 2]" thành
  "[1], [2]"), `make_preview` (đoạn trích cho người đọc bỏ dấu markdown, giữ ">" của ngưỡng; bằng chứng của judge vẫn
  dùng `make_snippet` không đổi), prompt không chứa
  cụm disclaimer, bộ câu hỏi decision model; thuần, không mock;
- application: graph thật với port giả (`tests/fakes.py`): smalltalk, chặn, ngoài phạm vi,
  grounded một vòng, refine nhiều vòng, partial khi hết ngân sách, abstain khi search lỗi, timeout,
  lưu lỗi; graph ReAct (`test_react_graph.py`);
- api: qua `httpx.ASGITransport`, kiểm SSE, header, `[DONE]`, problem+json, phân trang khi nhiều
  tin cùng `created_at`, CSRF;
- contract: `tests/contract/fixtures/ui-stream/<kịch bản>.sse` (blocked, completed-with-citations,
  no-evidence, persist-failed, timeout) do backend ghi, frontend kiểm bằng `uiMessageChunkSchema`
  của AI SDK;
- integration (`-m integration`, cần Docker): repository Postgres, adapter Qdrant qua
  testcontainers;
- server E2E `uv run python -m tests.e2e.server --port 8001`: app thật trên Postgres và Qdrant
  thật, xóa và tạo lại database E2E (tên phải chứa `e2e`), import bundle fixture dưới alias
  `e2e_chunks_current`, tiêm `ScenarioLlm` (kịch bản theo nội dung câu hỏi) và `FakeEmbedder`; cookie
  không bật `Secure`.

Cổng trước mỗi commit, chạy trong `backend/`: `uv run ruff check src tests && uv run ruff format
--check src tests && uv run pyrefly check --min-severity warn && uv run pytest -q`. pytest chạy với
`filterwarnings = ["error"]`; không thêm `# noqa` hay `# type: ignore`.

**Ngoài phạm vi**: tạo lại, sửa hay rẽ nhánh câu trả lời; nối lại stream sau khi mất kết nối;
endpoint AG-UI; rate limit cho chat; tính năng Skills; lưu text corpus trong bảng của hội thoại.

### 9. Lịch sử quyết định

Nguồn đọc bằng `git -C <repo> show <sha>:<path>`. Viết tắt: `S0911` =
`875eab9:backend/docs/superpowers/specs/2026-09-11-pharma-agent-backend-design.md`, `SWEB` =
`875eab9:backend/docs/superpowers/specs/2026-09-13-web-client-contract-design.md`, `SV2` =
commit `1b73f5b`, tệp specs ngày 2026-10-14 (bài mở rộng).

| Ngày | Quyết định | Thay cho | Lý do | Nguồn |
| --- | --- | --- | --- | --- |
| 2026-09-11 | Một service FastAPI, clean architecture, LangGraph, agentic RAG judge/refine với structured output | State machine tự viết; ReAct tool calling | Ưu tiên thư viện có cộng đồng; model rẻ làm tốt việc nhỏ, mỗi lời gọi một việc. Bài học từ DocMind: ngân sách có dự trữ, cổng "không evidence thì không trả lời grounded", tiến độ là contract công khai, sanitizer citation khi stream | `S0911` §1, §2, §14 |
| 2026-09-11 | Chat Completions qua OpenAI SDK, mỗi vai trò một endpoint | Responses API, LiteLLM | Tương thích server tự host và OpenRouter, đổi server chỉ đổi cấu hình | `S0911` §9, §14 |
| 2026-09-11 | Guardrail regex + LLM nhỏ, fail-open; không disclaimer y tế | Guardrail fail-closed | Lỗi guard không được chặn câu hỏi hợp lệ; giọng trả lời thẳng | `S0911` §2, §10 |
| 2026-09-11 | Kế hoạch triển khai 3 plan (core, platform, extras) | — | Đã chạy xong, kết quả nằm trong mã; plan bỏ | `875eab9:backend/docs/superpowers/plans/2026-09-11-pharma-agent-core.md`, `…/2026-09-12-pharma-agent-platform.md`, `…/2026-09-12-pharma-agent-extras.md` |
| 2026-09-12 | Skill theo Agent Skills specification | Định dạng skill tự đặt (`skill_id`, slug, mục bắt buộc) | Định dạng tự đặt sai chuẩn; sau đó cả tính năng bị gỡ (dòng 2026-09-16) | `875eab9:backend/docs/superpowers/plans/2026-09-12-pharma-agent-extras.md` (ghi chú đầu file) |
| 2026-09-13 | AI SDK UI Message Stream v1, encoder mỏng ở tầng API | Protocol SSE tự định nghĩa (`phase`, `token`, `done`, `error` sau `done`) | Frontend dùng thẳng AI SDK; AG-UI còn draft. `done` mang `persisted` thay cho sự kiện lỗi `PERSIST_FAILED` | `SWEB` §2, §3 |
| 2026-09-13 | Lịch sử là `UIMessage`, cursor keyset `{t, id}`, `POST /conversations` trước tin đầu | Danh sách thô, cursor datetime | Cursor datetime trùng hoặc sót khi nhiều tin cùng thời điểm | `SWEB` §4 |
| 2026-09-13 | Citation là hàng `message_citations` trỏ chunk version bất biến | Cột JSONB `messages.citations` chép text | Xem lại đúng văn bản mô hình đã đọc, kể cả khi release đổi (`isCurrent`) | `SWEB` §5 |
| 2026-09-13 | Cookie HttpOnly + session Postgres + CSRF cho trình duyệt, JWT bearer giữ cho CLI và test | JWT bearer trong `localStorage` | An toàn hơn cho trình duyệt; về sau bỏ cả bearer (dòng 2026-10-13) | `SWEB` §6 |
| 2026-09-13 | RFC 9457 cho mọi lỗi, operationId cố định, `export-openapi` | Ba dạng lỗi khác nhau | Frontend sinh client và type lỗi bằng orval | `SWEB` §7, §8 |
| 2026-09-13 | Server E2E trong `tests/` với LLM kịch bản, database và alias riêng | Cờ "fake mode" trong mã production | Không để đường giả trong production; không ghi đè dữ liệu dev | `SWEB` §9 |
| 2026-09-13 | Plan web P5–P7 và bảng tên chung | — | Đã chạy xong; plan bỏ | `875eab9:backend/docs/superpowers/plans/2026-09-13-{plans-overview,web-api-foundation,web-chat-stream,web-auth-e2e}.md` |
| 2026-09-15 | Reranker chỉ qua `/v1/rerank` (`native_rerank`) | Protocol `completion_logprobs` | Logprobs chấm sai bản 8B và buộc chép prompt giữa hai project | `S0911` §14 mục 5 |
| 2026-09-16 | Gỡ hẳn tính năng Skills; graph thành `guard → rephrase → search ⇄ (judge → refine) → answer` | Node `resolve_skills`, SKILL.md hệ thống và upload, bảng `skills` | Bớt một lời gọi LLM tùy chọn và một nguồn lỗi; tính năng không cần cho sản phẩm. Lúc đó chọn viết lại lịch sử migration và xóa tài liệu về Skills; spec này giữ lại dấu vết theo quy ước mới | `875eab9:docs/superpowers/specs/2026-09-16-remove-product-skills-design.md`, `875eab9:docs/superpowers/plans/2026-09-16-remove-product-skills.md` |
| 2026-09-16 | `PipelineOptions` cho ablation, chỉ mã truyền được | — | API luôn chạy đủ agent; harness tắt từng bước | commit `e9da813`, `c8d6273` |
| 2026-09-21 | Answer luôn thấy câu hỏi gốc; audience chỉ đổi cách nói | Answer chỉ thấy câu rephrase; người dân nhận câu trả lời ngắn | Phân tích e2e: rephrase làm rơi chi tiết, model nhỏ bỏ dữ kiện khi bị yêu cầu ngắn | commit `ca19494` |
| 2026-10-10 | Bỏ checkpointer LangGraph, bảng audit retrieval, `messages.phases` (migration 0010, 0011) | Checkpoint Postgres và job dọn, `retrieval_runs`/`retrieval_hits` | Chỉ ghi, không ai đọc; phân tích retrieval làm ở pharma-lab và Langfuse | commit `908287c`, `e7efa2c` |
| 2026-10-13 | Bỏ model mặc định `gpt-5-*` và đăng nhập JWT bearer | Model mặc định trong mã; bearer song song cookie | Thiếu model phải báo ngay; bearer vượt qua việc thu hồi phiên | commit `99981a0` |
| 2026-10-13 | Structured output sai shape thành `LlmError`; giới hạn output token theo endpoint | Lỗi pydantic làm hỏng cả lượt | Server không ép json_schema vẫn phải fail-open | commit `93c5863` |
| 2026-10-15 | Chunk là đơn vị đọc: bỏ hydrate, 5 chunk mỗi vòng, ngân sách evidence 60.000 ký tự, pack bỏ nguyên chunk từ đáy, citation một chunk | Hydrate theo strategy, top 8, 24.000 ký tự, citation là khối nhiều chunk | Văn bản LLM đọc trùng văn bản được đánh giá; không cắt giữa chunk. Plan đã xong (Task 1–11), bỏ | `414e317:docs/superpowers/plans/2026-10-15-chunk-reading-unit.md`, `SV2` §3.0c |
| 2026-10-15 | `candidate_k = 20` | 30 | Rerank 20 ứng viên mỗi query, như đánh giá | commit `0725481` |
| 2026-10-16 | Decision model (Jev, `provider = systemone`) cho guard và judge; refine `template`; refine theo độ tin cậy τ | Chỉ LLM cho mọi vai | Thí nghiệm bài mở rộng: vòng judge-refine không tốn lời gọi LLM; chỉ dùng qua cấu hình | `SV2` §2.1–§2.3 |
| 2026-10-18 | ReAct chạy trên `create_agent` của LangChain với middleware ngân sách; chỉ cho đánh giá | Vòng ReAct tự viết, `LlmPort.tool_call` | Dùng agent dựng sẵn, giữ luật miền ở middleware; điều kiện công bằng khi so với workflow | `SV2` §2.4, commit `4acbadc` |
| 2026-10-18 | Timeout riêng cho decision model, `recursion_limit = 64` | Dùng timeout LLM (180 giây cả retry) | Lời gọi kẹt phải bỏ trước deadline để guard còn fail-open | commit `74ef8df` |

### 10. Liên kết

- [corpus-data-pipeline](2026-11-15-product-design.md): corpus, chunker, release, embedding, reranker.
- [product-accounts-orgs](2026-11-15-product-design.md): tài khoản, phiên, CSRF, tổ chức, collection, triển khai.
- [engineering-guide](../../engineering-guide.md): phân tầng, import-linter.
- [frontend](2026-11-15-product-design.md): giao diện chat dùng stream và lịch sử ở mục 7.
- [evaluation](2026-11-15-evaluation-design.md): harness e2e dùng `PipelineOptions` và graph ReAct.
- [evaluation §3.9](2026-11-15-evaluation-design.md): lý do nghiên cứu của decision model và ReAct.

## Phần C. Corpus, pipeline dữ liệu và rerank

> Phần về bundle `knowledge-bundle/v1` (sections) và import corpus được thay bởi 2026-12-09-lab-production-split-design.md.

Ngày: 2026-11-15. Mô tả mã trên nhánh `v2.0.0` (commit `9732e8e`). Spec này gộp và thay cho 12
file spec, plan của corpus platform, seed-pipeline, chuẩn hoá dữ liệu seed và rerank native
(9/2026). Nguồn gốc từng quyết định ở mục 5.

### 1. Mục tiêu và phạm vi

Mục tiêu:

1. Mỗi chunk của corpus có danh tính bền vững và nội dung bất biến, để citation luôn trỏ đúng đoạn
   văn mà câu trả lời đã dựa vào, kể cả sau khi build lại corpus.
2. Postgres (schema `corpus`) là nguồn chính của corpus. Qdrant chỉ là index dẫn xuất.
3. Backend `pharma-agent` giữ mọi năng lực corpus lúc chạy: bundle, chia chunk, import, release,
   index, đọc corpus khi retrieval. `pharma-lab` là công cụ offline tạo dữ liệu gốc và chạy đánh
   giá; nó bàn giao bằng knowledge bundle và không ghi thẳng vào Postgres hay Qdrant.
4. Corpus hệ thống (`formulary`: Dược thư Quốc gia Việt Nam và tờ hướng dẫn sử dụng thuốc) và corpus
   người dùng tự soạn đi qua cùng một đường import.
5. Reranker chỉ có một protocol (`native_rerank`, `POST /v1/rerank`), dùng chung cho agent và đánh
   giá.

Phạm vi:

- `backend/src/pharma_agent/domain/corpus/`, `application/corpus/` (phần import, release, index),
  `infrastructure/persistence/postgres/corpus_*`, `infrastructure/retrieval/qdrant_index.py`,
  `qdrant_adapter.py`, `postgres_corpus.py`, `llama_cpp_reranker.py`, `rerankers.py`, nhóm lệnh
  `pharma-agent corpus`.
- `pharma-lab/`: nguồn dữ liệu, build `rag-final`, export và embed bundle, bố cục `data/`, archive
  dữ liệu, catalog model và cấu hình server reranker.
- `compose.local-models.yaml` (server embedding và reranker trên CPU).

### 2. Ranh giới và luồng dữ liệu

```text
pharma-lab source crawl     sitemap -> data/sources/leaflets/ (html, danh sách URL, manifest)
pharma-lab build            PDF Dược thư + HTML tờ hướng dẫn -> data/corpus/rag-final/ (sections + blocks)
pharma-lab validate         kiểm contract rag-final-v3
pharma-lab bundle export    rag-final -> data/corpus/formulary/ (knowledge-bundle/v1)
pharma-lab bundle embed     chunk_document của backend -> embeddings/<model_slug>.jsonl (Kaggle hoặc local)
pharma-lab bundle rechunk   bản sao bundle với chunking khác (thí nghiệm D2, D7)
pharma-agent corpus import  bundle -> release mới trong schema corpus + point Qdrant
```

- `pharma-lab` khai báo `pharma-agent` là dependency trong uv workspace và chỉ dùng mặt công khai
  của backend. Danh sách module được dùng nằm trong `pharma-lab/tests/test_backend_public_api.py`;
  phần corpus gồm `pharma_agent.domain.corpus.{bundle,identity,chunking,enrichment}` và
  `pharma_agent.infrastructure.composition`. Backend không import `pharma_lab`.
- Import-linter ép ranh giới: `pharma_lab` không import `pharma_agent.api` hay
  `pharma_agent.infrastructure.persistence`. Worker Kaggle (`integrations/kaggle/workers/`) không
  import backend, vì mã worker chạy trên kernel không có workspace. Kernel embed chỉ nhận text và
  hash.
- Backend là chunker duy nhất. `pharma-lab` gọi `chunk_document` để có `embedding_text` khi embed
  bundle và để sinh chunk đánh giá, nên chunk lúc đánh giá trùng chunk lúc chạy.

### 3. Thiết kế hiện hành: backend

#### 3.1 Knowledge bundle `knowledge-bundle/v1`

Model, đọc ghi và validate nằm trong `domain/corpus/bundle.py`. Hai phía dùng cùng một bộ kiểm.

```text
bundle/
  manifest.json
  documents.jsonl
  sections.jsonl
  glossary.json
  colloquial_mappings.json
  embeddings/<model_slug>.jsonl      tuỳ chọn, mỗi model một file
```

| File | Nội dung |
| --- | --- |
| `manifest.json` | `schema_version`, `collection {key, title}`, `generator {name, version, build_id}`, `source_digests`, số document và section, `files {tên: {sha256, bytes}}`, `embeddings [{model, dims, file}]`, `chunking {target_chars, max_chars, enrichment}` |
| `documents.jsonl` | `{key, kind, title, source {title, url}, attributes}`; `kind ∈ {drug_monograph, general_monograph, leaflet}` |
| `sections.jsonl` | `{key, document_key, heading, context_path[], ordinal, start_page, end_page, blocks[]}` |
| `blocks[]` | `{kind, markdown, start_page, end_page, table_key}`; `kind ∈ {prose, table, list, index_entries}` quyết định cách cắt một mục dài |
| `glossary.json` | Mảng `GlossaryEntry` (term, mở rộng tiếng Việt và tiếng Anh, alias, category) |
| `colloquial_mappings.json` | Mảng `{key, aliases[], visual_sign, product_names[], section_keys[]}` |
| `embeddings/<model_slug>.jsonl` | `{embedding_text_sha256, dims, vector}`; vector float32 little-endian mã hoá base64 |

- Key document: `drug:<slug>`, `general:<slug>`, `leaflet:<nhóm>:<slug>`. Key section trùng
  `section_id` của `rag-final`, nên gold của benchmark tiếp tục dùng được.
- Tờ hướng dẫn có `source.title = "Tờ hướng dẫn sử dụng"` và `source.url = null`. Tên và URL của
  website nguồn chỉ nằm trong `pharma-lab/data/sources/leaflets/manifest.json`, không vào bundle,
  DB, API hay prompt.
- `chunking` mặc định `target_chars = 4200`, `max_chars = 5600`, `enrichment = true`. Trường
  `enrichment` bị bỏ khỏi manifest khi bằng `true`, nên bundle cũ giữ nguyên digest.
- Validate (`read_bundle`, `write_bundle`): schema version, sha256 và kích thước từng file, key duy
  nhất, `document_key` tồn tại, `ordinal` không trùng, block không rỗng, trang hợp lệ, độ dài vector
  bằng `dims × 4` byte. Lỗi liệt kê đủ vị trí (file, dòng, field) và import dừng trước khi ghi.
- File embedding được đọc và ghi theo từng dòng (`read_bundle_embeddings`,
  `write_bundle_embeddings`); bộ nhớ chỉ giữ vector của một model. Manifest được thay nguyên tử
  dưới file lock.

#### 3.2 Chunker và danh tính

`domain/corpus/chunking.py`, `CHUNKER_VERSION = "chunker-v2"`.

- `chunk_document` gộp các mục liền kề của cùng một tài liệu theo thứ tự: thêm mục kế tiếp chừng
  nào tổng còn dưới `target_chars`. Mục dài hơn `max_chars` được cắt riêng theo `kind` của block
  (bảng lặp lại hai dòng đầu, danh sách cắt theo dòng không vỡ mục, prose cắt theo đoạn rồi câu),
  rồi các mảnh được gói lại tới `max_chars`. Không gộp qua tài liệu khác.
- Chunk là đúng văn bản LLM đọc; không còn hydrate. Text chunk giữ `## <heading>` của từng mục;
  `context_header` là `<tiêu đề> > <heading 1>; <heading 2>; ...`.
- `embedding_text` = header, tên colloquial chưa xuất hiện, chunk text, phần mở rộng thuật ngữ
  (`compose_embedding_text` trong `enrichment.py`). Với `enrichment = false` chỉ còn chunk text.
- Trên `formulary` hiện tại: 13.412 chunk, trung bình khoảng 1.000 token Qwen3, dài nhất khoảng
  3.100 token. Slot embed và ubatch reranker vì vậy là 4.096 token.
- `chunk_version_id = uuid5(NS, "chunk\x1f" + sha256(document_id, section_keys, chunk_text,
  embedding_text, CHUNKER_VERSION))`, với `NS = uuid5(NAMESPACE_URL, "pharma-agent:corpus:v1")`.
  `document_id` đã gắn collection, nên cùng một tài liệu ở hai collection là hai dòng riêng.
  `embedding_text` nằm trong id, nên đổi glossary hay colloquial mapping sinh chunk version mới và
  vector không bao giờ lệch text.
- `collection_id`, `document_id`, `section_id` là uuid5 tất định theo key. Release id là `uuid4`.
- Đổi thuật toán chia chunk thì tăng `CHUNKER_VERSION`; import lại tạo release mới.

#### 3.3 Schema `corpus` (Postgres)

Migration hiện hành: `0005` (tạo schema), `0012`, `0016`, `0018`–`0021`.

| Bảng | Cột chính | Ghi chú |
| --- | --- | --- |
| `collections` | `id, key, title, owner_user_id, owner_organization_id, visibility, current_release_id, deleted_at` | `visibility ∈ {private, organization, public}`; xoá mềm. Chủ sở hữu và quyền thấy thuộc spec `product-accounts-orgs` |
| `documents` | `id, collection_id, key, title, source_title` | unique `(collection_id, key)` |
| `sections` | `id, document_id, key, heading` | danh tính lâu dài của mục |
| `chunk_versions` | `id, document_id, ordinal, section_keys[], headings[], chunk_text, context_header, embedding_text_sha256, start_page, end_page, term_annotations, colloquial, chunker_version` | bất biến; không lưu `embedding_text` (dựng lại từ các cột khi cần) |
| `releases` | `id, collection_id, number, status, bundle_digest, chunker_version, embedding_model, stats, created_at, ready_at, published_at, retired_at` | `status ∈ {building, ready, retired}` |
| `release_chunks` | `release_id, chunk_version_id, document_id, ordinal` | chunk nào thuộc release nào |
| `source_documents`, `glossary_entries`, `colloquial_mappings`, `ingest_jobs` | nội dung người dùng soạn và job xuất bản (mục 3.6) | |

- Release hiện hành của collection là `collections.current_release_id`; `published_at` dùng cho
  rollback.
- `message_citations` (schema `public`) tham chiếu `corpus.chunk_versions` bằng FK `RESTRICT`, nên
  `gc` không xoá được chunk đang được trích dẫn. Citation lưu tham chiếu, không lưu bản sao text.
- Không có bảng embedding cache và không lưu vector trong Postgres. Vector nằm trong bundle và Qdrant.

#### 3.4 Import, release và dọn dẹp

`ImportKnowledgeBundle` (`application/corpus/import_bundle.py`) là đường ingest duy nhất.

1. `read_bundle` validate ở biên (CLI hoặc job xuất bản). `corpus import --collection` phải trùng
   `manifest.collection.key`, sai thì thoát mã 2.
2. `build_snapshot` dựng toàn bộ hàng (document, section, chunk version, release chunk) bằng chunker
   và hàm danh tính, trước khi chạm storage.
3. Bộ ba (`bundle_digest`, `CHUNKER_VERSION`, model embedding) trùng release hiện hành thì trả
   `no_change`; nếu Qdrant mất point thì ghi lại từ vector của bundle. `bundle_digest` băm nội dung
   tri thức và `chunking`, không băm generator hay file embedding.
4. Trùng một release `ready` chưa retire thì dùng lại (`reused`); trùng release `building` thì chạy
   tiếp release đó.
5. Còn lại: `stage_release` (một transaction, idempotent) ghi danh tính, chunk version và release
   `building`.
6. `IndexWriter` xử lý từng lô (`corpus.embed_batch_size` 32, `corpus.embed_max_concurrent` 1):
   vector lấy từ bundle nếu model và số chiều khớp, thiếu thì gọi embedder; ghi Qdrant ngay. Chạy lại
   sau lỗi bỏ qua point đã có.
7. Số point mang `release_id` bằng số `release_chunks` thì `ready` và ghi `stats`; lệch thì release
   ở lại `building` và lệnh báo lỗi.
8. `--publish`: một transaction đặt `current_release_id` và `published_at`.

| Lệnh `pharma-agent corpus` | Việc |
| --- | --- |
| `import <bundle> --collection <key> [--publish]` | Import bundle thành release |
| `releases [--collection]` | Liệt kê release, trạng thái, số chunk, release hiện hành |
| `publish <release_id>` | Trỏ release hiện hành tới một release `ready` |
| `rollback --collection` | Về release có `published_at` liền trước |
| `gc --collection [--keep N]` | Retire release cũ (mặc định giữ `corpus.gc_keep = 2`), cập nhật `release_ids` trên point, xoá point không còn release sống, xoá chunk version không release nào dùng (trừ chunk bị FK chặn), rồi section và document mồ côi |
| `reindex --collection` | Dựng lại point cho release chưa retire từ Postgres; embed lại toàn bộ qua embedder hiện tại (tốn tiền API). Khi còn bundle, `import` lại rẻ hơn vì dùng vector của bundle |
| `purge-deleted` | Dọn collection đã xoá mềm (cũng chạy trong job bảo trì hằng ngày) |

#### 3.5 Qdrant và đọc corpus lúc retrieval

- Một collection vật lý cho mỗi model embedding, `chunks_<model_slug>`: dense `dense_vector`
  (cosine, số chiều theo model) và sparse `bm25_sparse_vector` (modifier IDF, Qdrant server tự suy
  luận BM25 từ `models.Document(embedding_text)`). Metadata collection ghi `{embedding_model, dims}`.
- Alias `chunks_current` (setting `retrieval.qdrant_collection`) được tạo khi chưa có và không tự
  đổi. Server E2E và stack đánh giá dùng alias riêng.
- Point id là `chunk_version_id`. Payload chỉ có `collection_id` (payload index keyword `is_tenant=true`), `release_ids[]`,
  `document_id` (keyword index); không chứa text. HNSW để cấu hình mặc định. `release_ids` luôn được tính lại từ Postgres rồi ghi bằng
  `SetPayload`, không append trong Qdrant.
- Dense vector có thể để trên đĩa (`on_disk_vectors`) cho gói cloud ít RAM.
- Truy vấn: `QdrantHybridRetriever` đọc release hiện hành của các collection trong phạm vi từ
  Postgres ở mỗi lần search (không cache, nên publish và rollback có hiệu lực ngay), lọc theo từng
  cặp `collection_id` và `release_id`, lấy id và điểm (`hybrid` RRF, `dense`, `bm25`), rồi
  `PostgresCorpusReader.load_chunks` nạp text, header, trang, thuật ngữ trong một query.
- Phạm vi: chat qua API tìm trong các collection người dùng được thấy (`PostgresScopeResolver`);
  CLI và harness đánh giá dùng `retrieval.collections` (mặc định `["formulary"]`).
- `/health` và `pharma-agent check` có kiểm `corpus`: collection Qdrant tồn tại, metadata khớp
  model và số chiều đang cấu hình, mọi collection trong phạm vi có release hiện hành. Sai thì
  `degraded` với `CORPUS_NOT_READY`.
- Ràng buộc vận hành: corpus phải được import bằng đúng model embedding mà backend dùng. Local mặc
  định dùng Qwen3-Embedding-4B (2560 chiều), production dùng Qwen3-Embedding-8B (4096 chiều) qua
  OpenRouter, nên corpus import ở môi trường này không dùng được cho môi trường kia.

Vòng agent (số vòng search, gói evidence, `top_n`, citation trả cho client) thuộc spec
`backend-agent-api`.

#### 3.6 Corpus người dùng soạn

- Tài liệu Markdown, glossary và tên gọi colloquial do người dùng soạn nằm trong
  `source_documents`, `glossary_entries`, `colloquial_mappings` (`domain/corpus/source.py`).
- Xuất bản (`PublishService`) tạo `ingest_jobs`; job dựng `KnowledgeBundle` bằng
  `domain/corpus/authoring.py` (tách section theo heading, key tài liệu có tiền tố key collection)
  rồi gọi đúng `ImportKnowledgeBundle` với `--publish`. Bundle soạn trong app không kèm vector, nên
  mọi chunk được embed qua embedder đang cấu hình.
- Job idempotent: chạy lại sau lỗi tiếp tục cùng release. Local chạy trong tiến trình sau khi trả
  lời; trên Vercel chạy ngay trong request (giới hạn 300 giây).

Chủ sở hữu, quyền xem, quota và giao diện quản lý collection thuộc spec `product-accounts-orgs`.

#### 3.7 Reranker trong backend

- `RerankSettings.protocol ∈ {native_rerank, none}`. `NativeReranker` gửi một request
  `/v1/rerank` cho mỗi vòng search, chứa tối đa `max_candidates` ứng viên (mặc định 40, lấy xen kẽ
  giữa các query theo hạng RRF) và giữ `top_n = 5`. Endpoint có thể là llama.cpp, OpenRouter, TEI
  hay vLLM.
- Mặc định trong mã là server local (`qwen3-reranker:4b-q8_0` ở `localhost:11435`). `.env.example`
  của backend dùng OpenRouter `qwen/qwen3-reranker-8b`, bản Qwen3 reranker duy nhất OpenRouter phục
  vụ.
- Compose local đặt `MAX_CONCURRENT = 1`, `MAX_CANDIDATES = 15` và timeout bằng ít nhất 2 lần p95 CPU
  đo được.

### 4. Thiết kế hiện hành: pharma-lab

#### 4.1 Nguồn và build

- Dược thư: `data/sources/duoc-thu-quoc-gia-viet-nam.pdf`.
- Tờ hướng dẫn: `pharma-lab source crawl` đọc sitemap (URL lấy từ manifest; lần đầu cần
  `--sitemap-url`), giữ URL đúng dạng `<nhóm>/<slug>` thuộc danh mục thuốc, ghi
  `leaflets/urls/`, `leaflets/html/<nhóm>/<slug>.html` và `leaflets/manifest.json` (schema
  `leaflet-source-v1`: sitemap URL, ngày crawl, sha256 danh sách URL, path, size, sha256 và URL nguồn
  của từng file).
- `pharma-lab build` kiểm sha256 từng file HTML theo manifest rồi đọc trực tiếp; trích PDF, làm sạch,
  tách section, ghép bảng Docling đã curate, tích hợp tờ hướng dẫn. Kết quả là `corpus/rag-final/`
  theo contract `rag-final-v3`: chỉ `sections.jsonl`, `blocks.jsonl`, `validation_report.json` và
  `manifest.json` (build id, digest nguồn, digest dữ liệu curate). Build chạy trong
  `work/build/in-progress/`, publish nguyên tử; build lỗi giữ ở `work/build/failed/latest/`.
- `pharma-lab bundle export` ánh xạ section và block sang bundle, chép glossary và colloquial
  mapping, ghi vào thư mục tạm, validate bằng `read_bundle` rồi mới thay thư mục đích.
- `pharma-lab bundle embed --backend kaggle|local --model <m>` chạy `chunk_document` để lấy các cặp
  (`sha256(embedding_text)`, `embedding_text`) duy nhất, dùng cache `cache/text_embeddings/<model>.jsonl`,
  embed phần thiếu, rồi ghi `embeddings/<model_slug>.jsonl`. Bundle `formulary` hiện có vector của
  5 model Q8_0: `embeddinggemma:300m`, `bge-m3:567m`, `qwen3-embedding:{0.6b,4b,8b}`. Cơ chế chạy
  kernel và quota thuộc spec `kaggle-runs`.
- `pharma-lab bundle rechunk` sinh bản sao dưới collection khác với chunking khác:
  `formulary-sections` (`target_chars = 1`, mỗi mục một chunk, thí nghiệm D7) và `formulary-plain`
  (`enrichment = false`, thí nghiệm D2).

#### 4.2 Tên trung tính cho tờ hướng dẫn

Mọi định danh, prompt, code, test và tài liệu gọi nguồn này là `leaflet` hoặc "tờ hướng dẫn sử
dụng". Test chính sách repo (`pharma-lab/tests/test_repository_data_policy.py`,
`backend/tests/domain/test_prompts.py`) chặn tên website nguồn trong `backend/src`, `backend/skills`,
`pharma-lab/src`, `frontend/app` và trong prompt.

#### 4.3 Bố cục `pharma-lab/data/`

```text
data/
├── sources/     PDF Dược thư, leaflets/ (manifest.json, urls/, html/), curation/,
│                colloquial_mappings.json, term_glossary.json, vietnamese_valid_syllables.json
├── corpus/      rag-final/, formulary/, formulary-plain/, formulary-sections/
├── evaluation/  gold/, runs/<run>/ (run.json, candidates/, rerank/<model>/, reports/), e2e/, calibration/
├── cache/       text_embeddings/, query_embeddings/, rerank_scores/ (<model>.jsonl),
│                kaggle_profiles/<workload>/<model>.json, local_profiles/<workload>/<model>.json
└── work/        scratch: build, locks, bundle-embed, archive staging, logs/rerank/<model>.log
```

- Tên file và thư mục không chứa hash; digest và identity nằm trong `manifest.json` hoặc trong từng
  bản ghi cache. `<model>` là slug của catalog, ví dụ `qwen3_embedding_4b_q8_0`.
- Mỗi run đánh giá là một thư mục duy nhất; mở lại run với identity khác thì lệnh dừng và nêu trường
  khác nhau, `--force` thay thế nguyên tử. Lock: `work/locks/<đích>.<job|cache>.lock`.
- Cache chỉ nhận bản ghi đã niêm phong (có checksum); không còn nhánh đọc định dạng cũ.
- Git chỉ giữ file nhỏ: nguồn tự duy trì (trừ PDF và HTML), `manifest.json` và
  `validation_report.json` của corpus, `run.json`, `manifest.json`, `report.md` của run. Hook
  `check-added-large-files` chặn commit nhầm.

#### 4.4 Archive dữ liệu

- `pharma-lab data push` liệt kê file bị Git bỏ qua dưới `data/` (trừ `work/`), ghi luồng tar nén
  zstd, cắt thành phần tối đa 1,9 GiB, ghi `archive-manifest.json` (commit, sha256 từng file và từng
  phần) và tạo một version mới của dataset Kaggle private. Push từ chối chạy khi file có trong
  archive hiện tại bị thiếu ở máy, trừ khi có `--allow-removal`; lần push đầu cần chủ dự án xác nhận.
- `pharma-lab data pull [--dataset SLUG] [--version N]` tải, kiểm sha256 từng phần, giải nén, kiểm
  sha256 từng file; file khác checksum thì dừng trừ khi có `--force`.
- Mỗi dòng phiên bản chính của mã có một dataset riêng: `vipharmind-data-v2` cho v2. Các dataset của
  dòng v1 (bài nộp và camera-ready) đã đóng băng và `data push` từ chối ghi vào. Bảng version và tag
  nằm trong `pharma-lab/data/README.md`.

#### 4.5 Phục vụ reranker

- Catalog (`runtime/catalog.py`) chỉ có reranker `native_rerank`: `qwen3-reranker:{0.6b,4b,8b}-q8_0`
  và `bge-reranker-v2-m3:q8_0`. Mọi model tự host là bản Q8_0 đã công bố, ghim theo commit Hugging
  Face và sha256.
- Ba file Qwen3 là bản `-vimed`: template `rerank` trong GGUF đổi đúng một dòng instruction thành
  `Given a Vietnamese medical retrieval query, retrieve relevant passages that answer the query`,
  tạo bằng `gguf-new-metadata` (gói `gguf` 0.19.0, chạy tạm qua `uv run --no-project --with`). Lệnh
  và sha256 nằm trong `docs/superpowers/specs/2026-11-15-evaluation-design.md (phụ lục E)`.
- Mọi server reranker (Kaggle và compose) chạy
  `--reranking --kv-unified -np <slots> -c <ub × (slots + 1)> -b <ub> -ub <ub>` với `-ub` tối thiểu
  4096:
  - mỗi tài liệu phải nằm trọn một ubatch (prompt dài nhất của corpus khoảng 2.074 token ở chunker
    cũ, chunk hiện tại tới khoảng 3.100 token);
  - slot giữ KV của prompt trước cho tới khi tài liệu kế của nó vào batch, nên `-c` phải chừa một
    ubatch cho mỗi slot cộng một ubatch, không thì server báo `Context size has been exceeded`;
  - prompt dài hơn `-ub` là lỗi dữ liệu: server trả HTTP 500 `input is too large`, client đánh dấu
    không retry để worker dừng có thông báo thay vì restart server.
- Một `RuntimeCandidate` reranker là một mức server đầy đủ (`-np`, `-ub`, số tài liệu mỗi request,
  số request đồng thời, số luồng CPU). Các mức Kaggle T4 chia theo cỡ model (0.6b, 4b, 8b); mức CPU
  local là `(4, 4096, 1)`, 15 tài liệu mỗi request.
- Benchmark đầu-cuối chạy từng mức trên tải lấy phân tầng theo độ dài, ghi cặp/giây, p50, p95, trạng
  thái, lỗi. Mức đầu tiên hợp lệ là mốc; mức sau xếp hạng ứng viên khác mốc thì `invalid`
  (`rank_mismatch`). Không so điểm tuyệt đối vì cách llama.cpp gom batch làm điểm lệch vài phần
  trăm. Kaggle chọn cặp/giây cao nhất, CPU chọn p95 thấp nhất. Profile lưu ở
  `cache/kaggle_profiles/` và `cache/local_profiles/`.
- Identity tái dùng của job rerank (`reuse_sha256`) bỏ `runtime_profile`, nên đổi cấu hình runtime
  không làm mất checkpoint hay điểm đã chấm. Cache điểm khoá theo `model_sha256` và
  `request_contract_sha256`.
- `pharma-lab rerank --backend local` gửi một request cho mỗi câu hỏi qua service `llama-reranker`;
  `--benchmark` dựng lại service với biến `LLAMA_ARG_*` của từng mức và in cấu hình được chọn.
- `compose.local-models.yaml` (image `llama.cpp:server-b10920`) mặc định `-np 4`, `-ub 4096`,
  `-c 20480`, 12 luồng, đo trên Intel i5-13420H. Phép đo hiện có chạy ở `-ub 2048` (xem mục 6).

#### 4.6 Ràng buộc chung

- Python 3.12 (`.python-version`), uv workspace, `ruff.toml` chung, pyrefly strict, pytest coi warning là lỗi,
  import-linter; không thêm `noqa`, `type: ignore` hay tắt rule.
- Không giữ đường tương thích ngược: không cờ, không nhánh legacy, không migration dữ liệu cũ. DB
  production xuất phát trống.
- Lệnh chạy lâu (build, embed, benchmark, chấm Kaggle, push và pull archive) chạy trong tmux; log
  rerank ghi vào `work/logs/rerank/<model>.log`, không nằm trong `/tmp`.

### 5. Ngoài phạm vi

- Tự động chuyển model embedding (tạo collection mới, đổi alias `chunks_current`).
- Trang public và SEO cho corpus.
- Incremental sync hay hàng đợi worker riêng cho import.
- Lượng tử hoá tự làm và đổi engine suy luận (vLLM, TEI) cho phần tự host.
- Phương pháp và số liệu đánh giá retrieval, rerank: spec `evaluation`.
- Phiên Kaggle, chọn tài khoản theo quota, checkpoint qua phiên: spec `kaggle-runs`.

### 6. Vấn đề còn mở

- Mặc định reranker CPU trong `compose.local-models.yaml` lấy từ phép đo ở `-ub 2048` (p95 448,7 giây
  cho request 15 tài liệu), mức này từ chối prompt dài nhất. Cần đo lại ở `-ub 4096` với file Q8_0
  `-vimed` hiện hành. Việc này nằm trong plan `2026-11-15-evaluation.md` (Phần 2).
- `pharma-lab/README.md` còn ghi `bundle embed` dùng `chunk_section`; tên đúng là `chunk_document`
  (cùng plan trên).

### 7. Lịch sử quyết định

Bản gốc đọc bằng `git -C <repo> show <sha>:<path>`. Plan triển khai của các quyết định dưới đây
đều đã chạy xong và bị bỏ; kết quả nằm trong mã.

| Ngày | Quyết định | Thay cho | Lý do | Nguồn |
| --- | --- | --- | --- | --- |
| 2026-09-13 | Postgres schema `corpus` là nguồn chính, Qdrant là index dẫn xuất; chunk version bất biến với id băm | Corpus chỉ nằm trong payload Qdrant; `chunk_id = "{section_id}:chunk-NNN"` theo vị trí; quy tắc cũ cấm corpus vào Postgres | Id theo vị trí trỏ sang nội dung khác mà không báo khi đổi kích thước chunk hay sửa đoạn trước; Qdrant không có versioning dữ liệu trong collection. Tinh thần tách trạng thái app khỏi corpus giữ bằng schema riêng | `f9fc933:backend/docs/superpowers/specs/2026-09-13-corpus-platform-design.md` §1, §14 |
| 2026-09-13 | Backend sở hữu corpus lúc chạy; pipeline offline bàn giao bằng knowledge bundle và không ghi DB | Package `corpus-store` dùng chung; pipeline tự ghi SQL; pipeline sở hữu schema | Phần runtime vào backend, phần tạo dữ liệu tách riêng; backend không kéo torch, docling | như trên §2, §14 |
| 2026-09-13 | Bàn giao tri thức có cấu trúc (document, section, block), một chunker trong backend | Bàn giao chunk hoàn chỉnh từ pipeline | Một chunker cho cả dữ liệu gốc và dữ liệu người dùng | như trên §14 |
| 2026-09-13 | Một collection Qdrant mỗi model, phân vùng bằng payload `collection_id`, `release_ids` | Một collection mỗi release với alias | Khuyến nghị multitenancy của Qdrant; publish và rollback chỉ đổi con trỏ trong Postgres | như trên §8.3, §14 |
| 2026-09-13 | Citation lưu tham chiếu chunk version (FK `RESTRICT`) | Lưu bản sao `cited_text` | Chunk version bất biến nên không mất nội dung | như trên §14 |
| 2026-09-13 | Đổi tên `corpus-pipeline` thành `seed-pipeline`; evaluation gọi `RetrievalService` của backend | Retriever riêng trong pipeline | Đo đúng retrieval chạy thật | `f9fc933:backend/docs/superpowers/plans/2026-09-13-seed-pipeline.md`; plan domain, store-import, retrieval: `f9fc933:backend/docs/superpowers/plans/2026-09-13-corpus-domain.md`, `875eab9:backend/docs/superpowers/plans/2026-09-13-corpus-store-import.md`, `875eab9:backend/docs/superpowers/plans/2026-09-13-corpus-retrieval.md` |
| 2026-09-13 | Chuyển đổi bằng parity 100% giữa `chunk_section` và `chunks.jsonl` cũ (đạt 0 lệch trên 24.955 chunk), rồi xoá code parity | Chấp nhận lệch | Không đổi chất lượng khi chuyển nền tảng | spec 09-13 §7.3, §11; commit `a492358` xoá parity |
| 2026-09-14 | Bố cục 5 thư mục `sources/corpus/evaluation/cache/work`, tên không hash, một cây cho mỗi run, bỏ code tương thích ngược | `data/heavy/` 18 GB lẫn dữ liệu hai pipeline, run tách hai cây, tên sinh từ hash | Đọc được, dựng lại được, không nhánh legacy | `875eab9:seed-pipeline/docs/superpowers/specs/2026-09-14-seed-data-layout-design.md` §1–§6; plan `875eab9:seed-pipeline/docs/superpowers/plans/2026-09-14-seed-data-layout-code.md` |
| 2026-09-14 | Gọi tờ hướng dẫn là `leaflet`; nguồn gốc chỉ trong manifest nguồn nội bộ; `source.url = null` | Key và URL mang tên website nguồn trong bundle, DB, prompt, gold | Production không được lộ nguồn | spec 09-14 §2, §5, §7.1 |
| 2026-09-14 | Crawl thành cây HTML có manifest sha256 | Snapshot `tar.zst` có hash trong tên | Build kiểm từng file, không giải nén | spec 09-14 §6.4 |
| 2026-09-14 | `corpus gc` xoá cả section và document mồ côi | gc chỉ xoá chunk và revision | Đổi key để lại danh tính cũ | spec 09-14 §6.6; commit `69e534c` |
| 2026-09-14 | Archive Kaggle private bằng `data push/pull`, chia phần 1,9 GiB, kiểm sha256 | Dữ liệu chỉ ở máy | Khôi phục được trên bản clone mới; giới hạn khoảng 2 GB mỗi file khi upload qua API | spec 09-14 §9; plan `f9fc933:pharma-lab/docs/superpowers/plans/2026-09-14-seed-data-archive.md` |
| 2026-09-14 | Chuyển dữ liệu một lần bằng script không commit; dựng lại mọi run bằng CLI mới, ngưỡng Hit@10 không giảm quá 1 điểm, MRR không giảm quá 0,01 | Giữ dữ liệu cũ song song | Chứng minh số liệu trước khi xoá legacy | `f9fc933:pharma-lab/docs/superpowers/plans/2026-09-14-seed-data-migration.md` |
| 2026-09-15 | Bỏ hẳn `completion_logprobs`, chỉ còn `native_rerank` | Chấm yes/no bằng logprobs | GGUF Qwen3-Reranker-8B là bản classifier, llama.cpp lấy nhầm lớp đầu ra nên MRR 0,4797; `/v1/rerank` tính đúng softmax yes/no qua `cls.output.weight` | `f9fc933:pharma-lab/docs/superpowers/specs/2026-09-15-native-rerank-optimisation-design.md` §1, §4.1 |
| 2026-09-15 | Server reranker gom khối với `--kv-unified`, `-ub ≥ 4096`, `-c = ub × (slots + 1)`; chọn mức bằng benchmark đầu-cuối có kiểm thứ hạng | Quét chỉ số request đồng thời, một tài liệu mỗi request, `-ub 2048`, `UBATCH 512` trong compose | Rank pooling không dùng lại cache prompt; GPU chỉ chạy khoảng 30% ở mức ít slot; một prompt 2.074 token làm hỏng cả job ở `-ub 2048` | spec 09-15 §4.2, §4.3; plan `f9fc933:pharma-lab/docs/superpowers/plans/2026-09-15-native-rerank-serving.md` |
| 2026-09-15 | `reuse_sha256` của job rerank bỏ `runtime_profile` | Đổi cấu hình là mất checkpoint | Điểm không phụ thuộc cấu hình runtime | spec 09-15 §4.4 |
| 2026-09-16 | Qwen3 reranker dùng instruction tiếng Việt y tế (`-vimed`) | Template gốc (web search) | Bootstrap theo cặp trên 1.000 câu, quy tắc chốt trước: hiệu MRR@30 0,0445, KTC 95% [0,0306; 0,0585] | `f9fc933:pharma-lab/docs/superpowers/plans/2026-09-15-rerank-instruction-rollout.md`; commit `7c9260f`; `docs/superpowers/specs/2026-11-15-evaluation-design.md (phụ lục E)` |
| 2026-09-16 | Đổi tên `seed-pipeline` thành `pharma-lab` | `seed-pipeline` | Project đã chứa cả phòng thí nghiệm đánh giá, không chỉ build dữ liệu seed; dataset Kaggle giữ tên cũ để khỏi upload lại | commit `1541f79` |
| 2026-10-10 | Bỏ bảng và cột không ai đọc: `glossary_entries`, `colloquial_mappings` theo release, `documents.kind/source_url/attributes`, `sections.context_path/ordinal/retrieval_mode` (migration 0012); bỏ audit retrieval (0011) | Ghi đủ theo spec 09-13 §6.2 | Kết quả enrichment đã nằm trên chunk version; giá trị gốc còn trong bundle | commit `4c4c725`, `e7efa2c` |
| 2026-10-10 | Vector chỉ ở Qdrant và bundle; bỏ `corpus.embedding_cache` và `chunk_versions.embedding_text` (migration 0016); embed từng lô ngay trước khi ghi Qdrant | Cache embedding trong Postgres (khoảng 256 MB) để `reindex` không phải embed lại | Commit ghi: vector chỉ cần ở Qdrant, embedding text dựng lại từ các cột. Đổi lại, `reindex` phải embed lại toàn bộ | commit `afd4b10` |
| 2026-10-10 | Collection có chủ (user, tổ chức, hệ thống), xoá mềm; nội dung soạn trong app và job xuất bản đi qua `ImportKnowledgeBundle` (0018–0020) | Chỉ có corpus hệ thống; schema để sẵn `owner_user_id` | Corpus cá nhân dùng đúng đường ingest của CLI | commit `88f0c17`, `17f4f6b`, `aa70947`; chi tiết ở spec `product-accounts-orgs` |
| 2026-10-15 | Chunk là đơn vị đọc: `chunk_document` gộp mục tới `target_chars` 4.200, `max_chars` 5.600, `chunker-v2`; bỏ hydrate, `section_revisions`, `hydrate_strategy`, `RetrievalMode.INDEX_ONLY` (migration 0021); rag-final bỏ `chunks.jsonl` | `chunk_section` mỗi mục một chunk (`chunker-v1`, 3.000 ký tự), hydrate `full_section`/`chunk_window`/`search_only` | Mỗi mục một chunk cho 42.567 chunk trung bình 372 token; 91% mục chỉ có một chunk nên hydrate tốn truy vấn mà không thêm thông tin. Target 3.200 cho trung bình 781 token, 4.200 cho khoảng 1.000 | `v2.0.0:docs/superpowers/specs/spec thiết kế bài mở rộng 2026-10-14 §3.0c; plan `414e317:docs/superpowers/plans/2026-10-15-chunk-reading-unit.md`; commit `1b6f515` |
| 2026-10-15 | Mọi model tự host là Q8_0 đã công bố, ghim theo commit; file F16 xoá | Giữ F16 ở mọi nơi (spec 09-15) | Sinh token trên T4 bị giới hạn băng thông bộ nhớ; Q8_0 nửa dung lượng, chất lượng gần F16, mỗi model vừa một T4 | spec bài mở rộng (commit `03a1d62`, `04b7402`); commit `1fdfab1` |
| 2026-10-16 | Manifest bundle khai báo `chunking`; `bundle rechunk` sinh biến thể D2, D7 | Chunking cố định trong mã | Thí nghiệm ablation không cần sửa chunker | commit `6143ea4` |
| 2026-10-16 | Backend mặc định gọi OpenRouter cho embedding và reranker (8B) | Server llama.cpp local hoặc DeepInfra | Một key cho mọi model; production trên Vercel | commit `3eb0eb4`; `backend/.env.example` |
| 2026-10-26 | Mỗi collection Qdrant của stack đánh giá chỉ chứa corpus `formulary`; biến thể chạy trên stack riêng | Chung collection với `formulary_plain`, `formulary_sections` | Point thừa làm HNSW có bộ lọc release mất recall (dense 4B Hit@20 90,0% so với 97,2% khi tìm chính xác) và làm lệch IDF của BM25 | spec bài mở rộng §3.4 (sự cố đo 2026-10-26) |

### 8. Liên kết

- `2026-11-15-product-design.md`: vòng agent, evidence, citation API.
- `2026-11-15-product-design.md`: chủ sở hữu, quyền và quota của collection, xuất bản
  trong app, ra mắt production (nạp corpus lên Neon và Qdrant).
- `docs/engineering-guide.md`: quy tắc tầng và import-linter.
- `2026-11-15-kaggle-runs-design.md`: embed bundle và chấm rerank trên Kaggle, quota, checkpoint.
- `2026-11-15-evaluation-design.md`: benchmark, gold, run retrieval và rerank, số liệu.
- `2026-11-15-evaluation-design.md` (mục 3.9): thí nghiệm D2, D7 và số liệu trong bài.
- Plan còn mở: `docs/superpowers/plans/2026-11-15-evaluation.md`.

## Phần D. Thiết kế frontend ViPharmind

Ngày: 2026-11-15. Trạng thái: mô tả mã hiện hành trên nhánh `v2.0.0` (commit `9732e8e`). Thay cho
spec `frontend/docs/superpowers/specs/2026-09-13-frontend-v1-design.md` và phần frontend trong hai
spec ngày 2026-10-10 (luồng tài khoản, ra mắt sản phẩm).

### 1. Mục tiêu và phạm vi

Web client cho trợ lý tra cứu thuốc ViPharmind. Người dùng đăng nhập, hỏi đáp có trích dẫn nguồn,
quản lý tài khoản, tổ chức và bộ tài liệu (collection) của mình; superadmin có trang quản trị. Trang
public (giới thiệu, chính sách, điều khoản) render phía server để có SEO.

Phạm vi của spec này là mã trong `frontend/`: stack, cách render, tầng dữ liệu, các màn hình, quy tắc
giao diện, test và cách chạy. Quy tắc nghiệp vụ phía server (quyền, hạn mức, luồng OTP, pipeline xuất
bản) thuộc spec khác, xem mục 10.

Mục tiêu thiết kế:

1. Dùng thư viện có sẵn thay vì tự dựng: shadcn cho mọi widget, AI SDK cho chat, orval sinh client.
2. Kiểu dữ liệu đi thẳng từ OpenAPI của backend; dữ liệu mạng luôn có type do orval sinh hoặc được
   parse bằng zod.
3. Trình duyệt chỉ nói chuyện với một origin, nên cookie session là first-party và chat stream đi
   qua cùng proxy.
4. Tiếng Việt mặc định, tiếng Anh thứ hai; không có chuỗi giao diện viết cứng trong component.

### 2. Stack

Phiên bản pin chính xác trong `frontend/package.json` (cài bằng `--save-exact`).

| Tầng | Lựa chọn |
| --- | --- |
| Framework | React Router 8.3 framework mode, `ssr: true`; React 19.3; Vite 8; Node ≥ 24.15, npm |
| UI | shadcn CLI 4.21, style `base-nova` (Base UI 1.8), Tailwind 4, `@tailwindcss/typography`, lucide; toast của shadcn |
| Chat | `ai` 7 và `@ai-sdk/react` (`useChat`, `DefaultChatTransport`); `message-scroller` của shadcn (`@shadcn/react` 0.3); Streamdown 2.6 với `@streamdown/code`, `@streamdown/math` |
| Soạn tài liệu | Tiptap 3 (`starter-kit`, bảng, Markdown) |
| Bảng dữ liệu | `@tanstack/react-table` qua `data-table` của block `dashboard-01` |
| Dữ liệu | TanStack Query 5; client, zod schema và handler MSW sinh bằng orval 8 từ `frontend/openapi.json` |
| Form | react-hook-form 7 + `@hookform/resolvers` + zod 4; `libphonenumber-js` cho số điện thoại; `input-otp` cho mã |
| i18n | i18next 26, react-i18next 17, remix-i18next 8 |
| Theme | remix-themes 2.0 (cookie session ký bằng `THEME_COOKIE_SECRET`) |
| Ngôn ngữ, lint | TypeScript 7 strict + `noUncheckedIndexedAccess`; Oxlint type-aware (`oxlint-tsgolint`) `--deny-warnings`; Prettier + `prettier-plugin-tailwindcss` |
| Test | Vitest 5 (project `unit` trên Node, project `browser` trên Chromium qua `@vitest/browser-playwright`), MSW 2, `@shadcn/helpers`, Playwright 1.63 |

### 3. Kiến trúc lúc chạy

```text
Production (Vercel):
Browser ──► vipharmind.vercel.app (React Router server, Vercel Function)
              ├─ /api/*  ──► route api-proxy.ts ──► API_INTERNAL_URL (Vercel project vipharmind-api)
              └─ /*      ──► SSR, prerender, hoặc khung trang client-only

Local stack (compose.yaml):
Browser ──► nginx :WEB_PORT ── /api/ ──► backend:8000   (proxy_buffering off, gzip off, read_timeout 1h)
                             └ /     ──► frontend:3000  (react-router-serve)

Dev: `react-router dev` cổng 3000, Vite proxy /api → API_INTERNAL_URL (mặc định http://127.0.0.1:8000)
E2E: tests/e2e/proxy.ts (http-proxy-3) đóng vai nginx trên cổng 3200
```

- `app/routes/api-proxy.ts` chuyển tiếp method, header (bỏ `host` và header hop-by-hop), body và
  response, kể cả stream. Nó xin body không nén (`accept-encoding: identity`) để câu trả lời chảy
  ra ngay, và gắn header `X-Vipharmind-Proxy` bằng `API_PROXY_SECRET` để backend tin IP client mà
  proxy chuyển tiếp. Backend không với tới được thì trả 503 problem+json mã `BACKEND_UNAVAILABLE`.
- Ở local, Vite proxy, nginx và proxy E2E trả lời `/api` trước, nên route này không chạy; cùng một
  build chạy được cả hai nơi mà không có mã riêng cho test.
- Biến môi trường (`frontend/.env.example`): `API_INTERNAL_URL`, `PUBLIC_SITE_URL` (đọc lúc build cho
  canonical và hreflang của trang prerender), `API_PROXY_SECRET`, `THEME_COOKIE_SECRET`.
- `vercel.json` có cron hằng ngày gọi `/api/v1/health` để cluster Qdrant miễn phí không bị tạm dừng.
  Chi tiết deploy cả hai project Vercel: spec mảng 4 (mục 10).

### 4. Bố cục mã

```text
frontend/
  app/
    root.tsx            Layout (ThemeProvider, <html lang>), middleware i18n, QueryClientProvider,
                        Toaster, TooltipProvider, ErrorBoundary
    routes.ts           khai báo route (mục 5)
    routes/             module route mỏng, chỉ ghép feature
    features/<f>/       components/, hooks/, lib/; test đặt cạnh code
                        admin, audit, auth, chat, collections, conversations, landing, legal,
                        organizations, settings, shell
    components/ui/      shadcn sinh bằng CLI
    components/         composition dùng chung: tags-input, name-form, code-step, otp-code-field,
                        section-cards, data-table, document
    api/                fetcher.ts (mutator orval), query-client.ts, problem.ts, gen/ (output orval, commit)
    i18n/               config, middleware.server, locale.server, error-message, zod-locale,
                        resources/{vi,en}/<namespace>.json
    lib/  hooks/        csrf, form-errors, phone, theme.server, utils; use-mobile, use-countdown
  tests/                chỉ mã hỗ trợ: setup Vitest, MSW, fixture chat, helper render; tests/e2e/*.e2e.ts
  openapi.json  orval.config.ts  playwright.config.ts  vitest.config.ts  Dockerfile  vercel.json
```

Ranh giới import (ép bằng `.oxlintrc.json` và `app/architecture.test.ts`): code dùng chung không
import feature hay route; feature không import route; giữa các feature chỉ có các hướng
`chat → conversations`, `shell → auth, conversations`, `organizations → audit`,
`admin → auth, chat, audit`; không có vòng import. Quy tắc chung về bố cục và vị trí file test của
cả ba project nằm ở spec mảng 5; bảng hướng import chi tiết nằm trong `frontend/README.md`.

### 5. Route và cách render

| URL | Module | Render |
| --- | --- | --- |
| `/`, `/en` | `public/landing.tsx` (route id `landing-vi`, `landing-en`) | SSR + prerender; meta title, description, OG, `hreflang` vi, en, x-default |
| `/privacy`, `/en/privacy`, `/terms`, `/en/terms` | `public/privacy.tsx`, `public/terms.tsx` | SSR + prerender, hai ngôn ngữ |
| `/invitations/:token` | `public/invitation.tsx` | Public; xem trước lời mời, nút Đăng nhập, Đăng ký kèm `next=` |
| `/login`, `/register`, `/forgot-password` | `auth/*` | Khung SSR, form chạy ở client; đã đăng nhập thì chuyển thẳng |
| `/auth/google/callback`, `/auth/google/link-callback` | `auth/google-*.tsx` | Chỉ client |
| `/chat/:conversationId?` | `app/chat.tsx` | Chỉ client (`clientLoader` + `HydrateFallback`) |
| `/settings`, `/activity` | `app/settings.tsx`, `app/activity.tsx` | Chỉ client |
| `/organizations`, `/organizations/:organizationId/:tab?` | `app/organization(s).tsx` | Chỉ client |
| `/collections`, `/collections/:collectionId/:tab?`, `/collections/:collectionId/documents/:documentId` | `app/collection(s).tsx`, `app/document.tsx` (`documentId` là `new` thì tạo tài liệu mới) | Chỉ client |
| `/admin/:section?` | `app/admin.tsx` | Chỉ client; người không phải superadmin nhận 404 |
| `/api/*` | `api-proxy.ts` | Proxy (mục 3) |
| `POST /actions/locale`, `POST /actions/theme` | `actions/*` | Ghi cookie `lng`, cookie theme |
| `*` | `not-found.tsx` | SSR, có i18n |

Mọi route riêng tư nằm trong `routes/app/layout.tsx`. Layout này chạy `requireUser` ở
`clientMiddleware` (mỗi lần chuyển trang ở client) và ở `clientLoader` với `hydrate = true` (lần tải
trang đầu). `requireUser` gọi `queryClient.ensureQueryData(currentUserQueryOptions())`; lỗi 401 thì
`redirect("/login?next=<path>")`. Không dựa vào middleware phía server vì nó không chạy khi chuyển
trang ở client.

### 6. Tầng dữ liệu

#### 6.1 orval

- Output `api`: `client: "react-query"`, `httpClient: "fetch"`, `mode: "split"`, mutator
  `app/api/fetcher.ts`, TanStack Query v5, `useInfinite` theo tham số `cursor`, sinh handler MSW.
- Output `zod`: một file `app/api/gen/zod.ts`, zod 4, dùng cho form và kiểm dữ liệu stream.
- `npm run api:openapi` gọi `pharma-agent export-openapi` của backend để ghi `openapi.json`;
  `npm run api:generate` chạy orval; `npm run api:check` (cũng là hook pre-commit) báo lỗi khi output
  trong `app/api/gen/` không khớp `openapi.json`.

#### 6.2 Fetcher và lỗi

- Mọi request chạy trên trình duyệt (clientLoader và TanStack Query), URL tương đối `/api/v1/...`,
  `credentials: "same-origin"`, gửi `Accept-Language` theo `<html lang>`.
- POST, PUT, PATCH, DELETE gắn header `x-csrftoken` đọc từ cookie `csrftoken`.
- Response lỗi `application/problem+json` thành `ApiError {status, code, title, detail, errors[]}`.
  Thông báo hiển thị lấy từ namespace `errors` theo `code` (`apiErrorMessage`), thiếu thì dùng
  `title`.
- `QueryCache.onError` và `MutationCache.onError` đưa lỗi 401 về `/login?next=`, trừ query đánh dấu
  `meta.skipAuthRedirect` (ví dụ health đọc trước khi đăng nhập). `retry` bỏ qua lỗi 4xx.

#### 6.3 Form

react-hook-form + `zodResolver` với schema orval sinh (có thể mở rộng), giao diện bằng `Field`,
`FieldLabel`, `FieldError` của shadcn. Lỗi 422 trong `errors[]` gắn vào đúng field bằng
`form.setError`; lỗi khác vào lỗi cấp form. Thông báo lỗi của zod cũng dịch theo ngôn ngữ
(`i18n/zod-locale.ts`).

### 7. Màn hình

#### 7.1 Chat

```text
routes/app/chat.tsx
└─ ChatThread(conversationId?)
   ├─ không có id: NewChat (Empty + Composer + SourcesPopover)
   └─ có id: useListMessagesInfinite (trang đầu) → ChatSession
        ├─ useChat<PharmaUIMessage>({ id, messages, transport, dataPartSchemas, messageMetadataSchema })
        ├─ MessageScroller (giữ vị trí khi chèn tin cũ) → Message/Bubble → MessageParts
        ├─ OlderMessagesLoader
        └─ Composer (InputGroup + Textarea, nút Gửi/Dừng, giới hạn độ dài từ zod của orval)
ConversationSidebar nằm trong AppSidebar (feature conversations)
```

- `PharmaUIMessage = UIMessage<MessageMetadata, PharmaDataParts>`; type và schema lấy từ output
  orval nên stream được kiểm bằng đúng type của backend. Định dạng UI Message Stream do spec mảng 1
  quy định.
- **Transport** (`lib/chat-transport.ts`): `DefaultChatTransport` tới `getChatStreamUrl()`,
  `credentials: "same-origin"`, header CSRF; body là `{conversation_id, message}` với `message` là
  tin người dùng cuối cùng.
- **Hội thoại mới**: `POST /conversations`; nếu người dùng đã thu hẹp nguồn thì
  `PATCH /conversations/{id} {collection_ids}` trước (lỗi thì dừng, giữ bản nháp); rồi
  `navigate("/chat/<id>", {replace: true, state: {initialQuestion}})` và gửi câu hỏi. Part
  `data-conversation` cập nhật tiêu đề trong cache sidebar.
- **Phạm vi nguồn** (`SourcesPopover`): `combobox` chọn nhiều có ô tìm, nhóm Công khai, từng tổ
  chức, Của tôi, Khác, và nút "Tất cả nguồn tôi được thấy". `null` là tìm mọi collection được thấy.
  Danh sách collection chỉ tải khi mở popup; lựa chọn hiện ngay rồi mới lưu vào hội thoại.
- **Tải tin cũ**: chỉ tải khi người dùng đã cuộn lên đầu, hoặc khi đã đo được thread vừa khung nhìn
  (ResizeObserver); `MessageScroller` giữ vị trí đọc khi chèn ở đầu. `MessageScrollerItem` không dùng
  `content-visibility: auto` vì làm lệch vị trí khi chèn.
- **Hiển thị** (`describeMessage` → `MessageParts`):

| Dữ liệu | Hiển thị |
| --- | --- |
| `data-phase` | `agent-status`, nhãn i18n theo phase (`guarding`, `understanding`, `searching`, `reading`, `answering`); chỉ hiện khi đang stream |
| `data-evidence` | `retrieval-chunks` (`collapsible` + `item`) |
| `text` | `AnswerMarkdown`: Streamdown, `[n]` đổi thành thẻ `cite-ref` trước khi render, thẻ đó render bằng `CitationMarker` |
| `source-document` | `SourcesList` / `sources`: nút "N nguồn" mở danh sách |
| `metadata.status` `blocked`, `redirected` | `guardrail-notice` (`alert`) |
| `metadata.status` `error`, `timeout`, hoặc lỗi mạng | `error-state` với nút thử lại đúng câu hỏi |
| `metadata.persisted === false` | Không cho phản hồi; toast báo không lưu được lượt này |

- **Trích dẫn**: `CitationMarker` dùng `inline-citation` trên `hover-card` để xem trước nguồn, mục,
  trang. Bấm marker hoặc thẻ nguồn mở `CitationSheet` (`Sheet` trên desktop, `Drawer` trên mobile)
  gọi `GET /messages/{id}/citations/{index}` và hiện tài liệu, mục, trang, cảnh báo khi nguồn đã có
  phiên bản mới (`is_current`), và toàn văn đoạn được trích bằng Streamdown tĩnh. Mỗi trích dẫn là
  đúng một chunk.
- **Phản hồi**: Copy, 👍, 👎 (`POST /messages/{id}/feedback`); 👎 mở `feedback-dialog`
  (`toggle-group` lý do + `textarea` ghi chú). Trạng thái đầu lấy từ `metadata.feedback`, cập nhật
  lạc quan vào cache.
- **Lỗi**: 401 về đăng nhập; 404 `CONVERSATION_NOT_FOUND` toast rồi về `/chat`; 503 (kể cả
  `BACKEND_UNAVAILABLE`) hiện `AgentUnavailableBanner`; Dừng gọi `stop()`, lượt không được lưu.
- Không có tạo lại, sửa, rẽ nhánh câu trả lời.

#### 7.2 Tài khoản

| Màn hình | Nội dung |
| --- | --- |
| `/register` | Tab email (tên, email, mật khẩu, rồi nhập mã) và tab số điện thoại (số, rồi nhập mã) |
| `/login` | Email và mật khẩu, số điện thoại kèm mã, nút Google. `EMAIL_NOT_VERIFIED` thì tự gửi mã và chuyển sang bước nhập mã |
| `/forgot-password` | Email, rồi mã và mật khẩu mới |
| `/settings` | Hồ sơ (tên hiển thị); Tài khoản (email, số điện thoại, mật khẩu, liên kết Google, danh sách phiên); ngôn ngữ; giao diện sáng, tối, theo hệ thống |
| `/activity` | Nhật ký thao tác của chính mình |

Tab số điện thoại và nút Google chỉ hiện khi health báo `phone_sign_in_enabled`,
`google_sign_in_enabled` (`useSignInOptions`); tài khoản đã liên kết Google vẫn thấy mục đó để gỡ.
Thành phần dùng chung: `code-step` và `otp-code-field` (dán cả mã, nút gửi lại có đếm ngược), ô số
điện thoại mặc định `+84`. Quy tắc OTP, giới hạn gửi và quy tắc liên kết Google: spec mảng 4.

#### 7.3 Tổ chức, collection, quản trị

| Feature | Nội dung |
| --- | --- |
| `organizations` | Danh sách, tạo tổ chức; trang chi tiết có tab Thành viên, Lời mời, Collection, Nhật ký; tab không có quyền thì ẩn; xoá thành viên phải xác nhận. Trang nhận lời mời `/invitations/:token` |
| `collections` | Danh sách collection (`item`) kèm thanh hạn mức (`progress`). Trang collection có tab Tài liệu, Thuật ngữ, Tên gọi dân gian, Bản phát hành, nút Xuất bản và hộp tiến độ job (poll). Trang soạn tài liệu dùng Tiptap với thanh công cụ `toggle`, tải lên `.txt`/`.md` mở trong cùng trình soạn thảo. "Công khai" chỉ hiện với superadmin; collection hệ thống chỉ đọc |
| `audit` | Danh sách sự kiện dùng chung, mỗi sự kiện là một câu dựng từ `action`, `details` và `subject_name` (tên người được nhắc tới, "một thành viên" khi không biết); thao tác của superadmin có nhãn riêng |
| `admin` | Theo block `dashboard-01`: thẻ số liệu (`section-cards`) và các mục Người dùng, Tổ chức, Collection, Job (cột collection hiện tên lấy từ danh sách collection), Nhật ký, bảng là `data-table`. Xem hội thoại của người dùng bằng `ReadOnlyThread`, dùng lại component tin nhắn của `chat` |
| `legal`, `landing` | Trang giới thiệu, Chính sách quyền riêng tư, Điều khoản sử dụng, hai ngôn ngữ, prerender; footer có link |

Quyền, hạn mức và luồng xuất bản do backend quyết định; frontend chỉ ẩn những gì người dùng không có
quyền. Chi tiết: spec mảng 4.

#### 7.4 Khung ứng dụng

Block `dashboard-01` của shadcn: `AppSidebar` (logo, `NavMain` gồm Chat, Tổ chức, Collection, Hoạt
động; danh sách hội thoại; `NavSecondary` gồm Cài đặt và Quản trị khi là superadmin), `NavUser` (menu
người dùng, đăng xuất), `SiteHeader`. Sidebar thu gọn thành icon; trên mobile là sheet.

### 8. i18n, theme, giao diện

- **i18n**: remix-i18next middleware ở `root.tsx`. Thứ tự xác định ngôn ngữ: tiền tố `/en` của
  trang public (`findLocale`, kể cả request dữ liệu `/en.data`) → cookie `lng` → `Accept-Language`
  → `vi`. Trang riêng tư không có tiền tố ngôn ngữ. Bản dịch JSON đóng gói sẵn, namespace theo
  feature (`admin`, `audit`, `auth`, `chat`, `citations`, `collections`, `common`, `errors`,
  `landing`, `organizations`, `settings`); key có type; test bắt `vi` và `en` có cùng bộ key.
- **Theme**: remix-themes với cookie session; `ThemeProvider` + `PreventFlashOnWrongTheme`; action
  `/actions/theme`; không chọn gì nghĩa là theo hệ thống; trang prerender theo hệ thống.
- **Quy tắc giao diện**: mọi widget từ shadcn core (`base-nova`). Trước khi dựng gì, xem registry
  (`npx shadcn@latest view`), có thì `shadcn add` rồi sửa file CLI sinh ra; không gõ lại block thành
  component mới, không dùng registry thứ hai (không AI Elements), không thêm thư viện UI khi shadcn
  hoặc thư viện đã cài đáp ứng được. Ngoại lệ duy nhất: Tiptap và Streamdown. Bảng ánh xạ phần giao
  diện sang component shadcn và danh sách file `components/ui/` cố ý khác registry vì jsx-a11y nằm
  trong `frontend/README.md`, mục "UI components"; `shadcn add` muốn đè các file đó thì giữ bản local.
- Không có cảnh báo y khoa trong giao diện của agent.

### 9. Chất lượng và test

| Việc | Cấu hình |
| --- | --- |
| Gate mỗi thay đổi | `npm run lint && npm run format && npm run typecheck && npm test` trong `frontend/` |
| Lint, type | Oxlint type-aware, warning là lỗi, bỏ qua `node_modules/**`; TypeScript strict. Không `oxlint-disable`, `@ts-ignore`, `@ts-expect-error`; không ép kiểu `as T` (trừ `as const`) |
| Pre-commit ở root | `frontend-lint`, `frontend-format`, `frontend-typecheck`, `frontend-api-drift` |
| Unit (Node) | `app/**/*.test.ts(x)`: cite markers, chèn tin cũ, problem+json, CSRF, mapping message, i18n, cấu trúc kiến trúc |
| Browser (Chromium) | `app/**/*.browser.test.tsx` với MSW (`onUnhandledRequest: "error"`): chat dựng stream bằng `@shadcn/helpers`, cuộn tải tin cũ, citation, form tài khoản, tổ chức, collection, trình soạn thảo, admin. `console.error`/`console.warn` làm test fail |
| Contract | `ui-stream-contract` đọc fixture `.sse` của backend, kiểm từng chunk bằng schema của `ai` và render không lỗi |
| E2E | Playwright khởi động ba server: server E2E của backend (:8001, FastAPI thật, Postgres, Qdrant, LLM giả), bản build production của frontend (:3100), proxy một origin (:3200, `baseURL`). Spec: `account`, `admin`, `auth`, `chat`, `collections`, `organizations`, `public`, `settings` |

Ảnh Docker `frontend/Dockerfile` (nhiều stage trên `node:24-alpine`, chạy `react-router-serve` bằng
user không phải root, cổng 3000) dùng cho stack local qua `compose.yaml` (service `frontend` và
`nginx`, cấu hình `devops/nginx/conf.d/default.conf`) và là đường lùi nếu rời Vercel.

### 10. Ngoài phạm vi

- Trang corpus public, PWA, analytics.
- Tạo lại, sửa, rẽ nhánh câu trả lời (backend không hỗ trợ).
- Xác thực hai lớp, đăng nhập bằng nhà cung cấp khác Google.
- Biểu đồ trên trang admin khi chưa có endpoint thống kê theo thời gian.
- Skills của sản phẩm: đã bỏ hẳn (mục 11). URL `/skills` rơi vào trang 404.

### 11. Lịch sử quyết định

| Ngày | Quyết định | Thay cho | Lý do | Nguồn |
| --- | --- | --- | --- | --- |
| 2026-09-13 | React Router 8 framework mode, SSR cho trang public, trang riêng tư chỉ client | TanStack Start (còn RC), TanStack Router SPA (không SSR), Next.js | Người kế nhiệm Remix, stable, có SSR cho trang public sau này | `875eab98c6:frontend/docs/superpowers/specs/2026-09-13-frontend-v1-design.md` §17 |
| 2026-09-13 | AI SDK `useChat` + UI Message Stream, `MessageScroller` của shadcn | Runtime assistant-ui; LangGraph `useStream`; AI Elements | assistant-ui không phân trang history và không giữ vị trí khi chèn tin cũ; `useStream` cần LangGraph Server; AI Elements ghim `ai@6` | như trên |
| 2026-09-13 | orval sinh client, zod, MSW | @hey-api/openapi-ts (crash với TS 7), openapi-typescript + openapi-fetch | Stable, chạy với TS 7, có zod và mock | như trên |
| 2026-09-13 | Oxlint type-aware + Prettier, TypeScript 7 | Biome; ESLint (phải ở TS 6) | Lint type-aware stable trên TS 7; Prettier sắp class Tailwind 4 ổn định | như trên |
| 2026-09-13 | Cookie HttpOnly cùng origin + CSRF | BFF trong React Router; JWT trong `localStorage` | An toàn, cho phép SSR, thu hồi được phiên | như trên |
| 2026-09-13 | Base UI, i18next + remix-i18next, remix-themes, react-hook-form, Vitest, npm | Radix; Lingui, Paraglide; next-themes; TanStack Form; Jest; pnpm | Mặc định mới của shadcn; phổ biến, hỗ trợ middleware React Router 8; chạy thẳng trên Vite | như trên |
| 2026-09-13 | Bỏ `content-visibility: auto` trên item tin nhắn; chỉ tải tin cũ khi đã cuộn lên hoặc thread vừa khung | Tải trang cũ khi scroller báo chưa tới đầu | Bù vị trí khi chèn bị lệch cả khối; scroller báo `start: false` trước khi đo, gây tải thừa khi mở hội thoại | commit `078f1c9`, `dcc14d5` |
| 2026-09-16 | Bỏ trang `/skills`, feature `skills`, part `data-skills`, badge skill trong chat | Skills hệ thống và `SKILL.md` của người dùng (spec v1 §11) | Bỏ cả năng lực Skills của sản phẩm như chưa từng có | `875eab98c6:docs/superpowers/specs/2026-09-16-remove-product-skills-design.md`; commit `0efa031` |
| 2026-10-10 | Gộp `citations` vào `chat`; mọi feature có `components/`, `hooks/`, `lib/`; hướng import một chiều ép bằng lint và test | Feature `citations` riêng, import vòng với `chat` | Hai feature import lẫn nhau, citation chỉ hiện trong câu trả lời | commit `3e6e95f` |
| 2026-10-10 | Luồng tài khoản OTP: đăng ký, đăng nhập email hoặc số điện thoại, quên mật khẩu, quản lý email, số, Google, phiên trong cài đặt | v1 chỉ có email/mật khẩu, Google; cài đặt chỉ có tên và đổi mật khẩu; quên mật khẩu ngoài phạm vi | Đưa sản phẩm lên production | `d71e19237d:docs/superpowers/specs/2026-10-10-account-flows-design.md` §7 |
| 2026-10-10 | Tổ chức, collection, soạn tài liệu Tiptap, nhật ký, trang admin, trang pháp lý, nút Nguồn trong chat | Không có | Hoàn thiện sản phẩm để ra mắt | `d71e19237d:docs/superpowers/specs/2026-10-10-product-launch-design.md` §8 |
| 2026-10-10 | Chỉ dùng shadcn core; dựng lại các element chat bằng `alert`, `hover-card`, `item`, `toggle-group`; khung app và admin từ block `dashboard-01` | Element copy từ registry assistant-ui vào `app/components/elements/`; `PreviewCard` của Base UI cho xem trước citation; sidebar tự dựng | Một nguồn component, bớt code tự viết, đồng bộ style | spec ra mắt §8.1; commit `9e9eb47`, `4271fe7`, `004208d` |
| 2026-10-10 → 10-13 | Deploy frontend lên Vercel, route `api-proxy.ts` giữ một origin; không dùng preset `@vercel/react-router` | nginx + `react-router-serve` trên host riêng là đường chính | Miễn phí, không ngủ; preset làm hỏng build với React Router 8; proxy giữ cookie first-party | commit `ede81dc`, `64ae3f4`; spec ra mắt §9 |
| 2026-10-13 | Fetcher chỉ chạy trên trình duyệt; bỏ nhánh chuyển tiếp Cookie phía server; element chat dời vào `features/chat/components/elements/` | Fetcher có base URL nội bộ cho loader SSR (v1 §7.2) | Chưa trang public nào gọi API; code chết | commit `9e3763e` |
| 2026-10-15 | Citation chỉ còn một chunk; `CitationSheet` bỏ chiến lược hydrate và danh sách chunk | Sheet hiện "toàn bộ mục / đoạn và lân cận / một đoạn" với chunk `matched` tô nổi | Retrieval đọc chunk nguyên trạng (spec mảng 2) | commit `864126f` |

Ba plan cũ của frontend (`frontend-foundation`, `frontend-chat`, `frontend-skills-settings-e2e`)
đã chạy xong và bị xoá; đọc lại ở `875eab98c6:frontend/docs/superpowers/plans/<tên>.md`.

### 12. Liên kết

- `2026-11-15-product-design.md`: API web, UI Message Stream, fixture contract, server E2E.
- `2026-11-15-product-design.md`: corpus, collection, chunk và citation.
- `2026-11-15-product-design.md`: tài khoản, OTP, tổ chức, quyền, hạn mức, xuất bản,
  deploy Vercel.
- `docs/engineering-guide.md`: quy tắc bố cục và ranh giới import của các project.
