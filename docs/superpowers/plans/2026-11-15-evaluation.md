# Thực nghiệm và bài báo: việc còn lại (plan)

Spec: `docs/superpowers/specs/2026-11-15-evaluation-design.md` (mục 3.9 là ma trận thí nghiệm, phụ lục R là nghiên cứu nền).

## Bắt đầu từ đây (cập nhật 2026-12-09, dành cho phiên mới)

Chủ dự án nói "tiếp tục làm paper" nghĩa là: **làm Phần 3 của file này** (ma trận H, A1–A4, B, C, D6, E1–E5,
D2, D4, D5, rồi viết bài). Bài là SoICT 2026 đang được viết tiếp tại chỗ (không có "bài v2" riêng): nguồn ở
`docs/report/`, số liệu chỉ lấy từ file báo cáo của run. Đợt tách lab/production đã xong (xem
`plans/2026-12-09-lab-production-split.md`); mã thí nghiệm nằm trong `lab/pharma-lab/`, backend không liên quan.

**Trạng thái:** dữ liệu, golden v4, tập hiệu chuẩn, mã đo và Kaggle đã sẵn sàng; **chưa có run e2e nào** trên golden v4.

**Quyết định đã chốt (đừng hỏi lại):**
- Chỉ dùng credential `codex` cho model thương mại (Anthropic và Google siết token thuê bao); Jev qua OpenRouter.
- Model: Qwen3.5-9B (Kaggle, `enable_thinking=false`), GPT Luna (`--llm codex`, `reasoning_effort="none"`), GPT Sol làm trần (không quét τ).
- Reasoning tắt cho mọi model; judge chính là model GPT qua proxy (backend `openai-compatible`), khác model đang trả lời.
- Hiệu chuẩn Jev trên `judge_set_1000.jsonl` (1.000 câu, 129 thiếu bằng chứng); `data/` là gitignored.

**Đang chặn (chủ dự án làm):**
1. Credential `codex` hiện hỏng (`auth_unavailable`, token không hợp lệ); đăng nhập lại, gồm tài khoản Plus cho Sol (kiểm `/v1/models`; nếu thiếu Sol thì nâng ghim `eceasy/cli-proxy-api` lên `v8.1.19`).
2. Khoá và credit OpenRouter cho Jev (Task 3.2, 3.3, 3.4 smoke, A3, A4, B).
3. Giá `gpt-6-luna` và Sol, id Sol (Task 3.1).
4. Quota Kaggle: `acc1`–`acc3` đặt lại 2026-12-12.

**Làm được ngay, không chờ ai:**
- Task 3.4 phần mã (cờ `--decision jev`, kernel nhận vai Jev) viết test trước, chưa cần khoá thật.
- Phần 1 của file này (sửa số liệu cũ trong phụ lục F, G của spec: "500 câu", "150 câu", `e2e-v2-*`).
- Task 3.10 viết các phần bài không cần số (Related Work, Methods theo golden v4, Limitations).
- Task 3.5 (giá embedding/reranker của agent) nếu đọc được giá OpenRouter.

**Thứ tự chạy khi mở khoá:** 3.1 → 3.2 → 3.3 → 3.4 → 3.5 → 3.6 (A1, A2) → 3.7 (A3, A4, B) → 3.8 (C, D6, E) → 3.9 (D2, D4, D5, có thể chạy song song 3.6 vì chỉ tốn quota Kaggle) → 3.10. Mỗi run chạy thử `--limit 20` trước.

**Quy ước của bài (đừng vi phạm):**
- Không đặt tên file, thư mục, mục hay plan nào là "paper v2". Nguồn bài sửa tại chỗ trong `docs/report/` (cũng `docs/presentation/`, `docs/poster/`); ghi chú nghiên cứu và mã chỉ nằm trong `docs/superpowers/`.
- Số trong bài lấy từ `docs/report/` và file báo cáo của run; không nêu cảnh báo "run lệch bài".
- Không viết "dược sĩ duyệt toàn bộ golden v4": model duyệt (Claude Sonnet audit, Claude Opus đọc lại 1.000 câu), dược sĩ chỉ xem lướt (nhãn `[model-review]` trong `authoring/pharmacist/verdicts.jsonl`). Vẫn cần nhãn dược sĩ chấm mù (50 câu mỗi cấu hình chính) để hiệu chuẩn judge.
- Model tự host (Qwen3.5-9B, embedding, reranker) chạy trên Kaggle, kể cả khi phải chờ quota; model thương mại qua `cli-proxy-api` chỉ với credential `codex`; Jev qua OpenRouter. Production dùng OpenRouter cho mọi model. Không dùng OpenRouter cho run thí nghiệm của Qwen hay retrieval.
- Nghiên cứu đang chạy (D2, D4, D5, Jev, so với ReAct): không mô tả là đã dừng. Lab không import `pharma_agent`; giải pháp thắng được backend viết lại theo chuẩn repo.
- Làm trực tiếp (test trước, check của project đã đổi), review một lần ở cuối; không dùng luồng subagent-driven-development trừ khi chủ dự án yêu cầu.
- Công cụ làm slide (`ppt-master`) cài ở `~/.local`; chạy bằng `/usr/bin/python3`, không tạo thêm venv.

**Cách làm:** theo `AGENTS.md` (làm trực tiếp, không subagent-driven; test trước; chạy check của project đã đổi; agent được `git commit`, không `git push`, không dòng ghi công AI). Tick `[x]` vào plan khi xong việc và ghi lại số/đường dẫn run vào spec mục 3.9.

## Phần 1. Đánh giá: guide theo golden v4 Implementation Plan

**Trạng thái (2026-11-15):** chưa bắt đầu. Các ablation còn dở (D2, D4, D5) phục vụ bài mở rộng;
thiết kế của chúng ở spec.

**Goal:** Hai guide của pharma-lab mô tả đúng golden v4 đang dùng.

**Architecture:** Chỉ sửa tài liệu, không đổi mã.

**Tech Stack:** Markdown.

**Spec:** `docs/superpowers/specs/2026-11-15-evaluation-design.md` (mục 3.6).

### Global Constraints

- Số liệu lấy từ `pharma_lab/e2e/golden.py` và mục 3.6 của spec, không lấy từ guide cũ.
- Commit không thêm dòng ghi công AI.

### Review Focus

- Dòng lịch sử nói về golden v1 (500 câu) vẫn được giữ, chỉ sửa chỗ tả golden hiện hành.

---

#### Task 1: Guide khớp golden v4

**Files:**
- Modify: `docs/superpowers/specs/2026-11-15-evaluation-design.md (phụ lục F)` (câu mở đầu "bộ golden 500 câu"; ví dụ tên run
  `e2e-v2-*` chuyển sang `e2e-v4-*`; đoạn "Cặp model được chọn từ bảng retrieval v2... không cố định
  trước" thay bằng cặp đã chốt)
- Modify: `docs/superpowers/specs/2026-11-15-evaluation-design.md (phụ lục G)` (mục multi_hop còn tả 150 câu và loại
  `retrieval_miss`, `noisy_retry`; mục answerable còn 30 mỗi nhóm, colloquial 20, glossary 10; lát 60;
  multi-turn 50 với quota 7/7/6; đoạn "Golden chỉ dùng cho run e2e khi lệnh trả `complete`")

- [ ] **Step 1:** Sửa mọi con số theo `ANSWERABLE_GROUP_QUOTAS`, `SLICE_QUOTAS`, `MULTI_TURN_QUOTAS`,
  `MULTI_HOP_QUOTAS` trong `pharma_lab/e2e/golden.py` và mục 3.6 của spec. Đoạn dược sĩ: ghi rằng
  golden v4 dùng cho run e2e sau hai vòng duyệt bằng model, lệnh `pharmacist-*` dành cho vòng duyệt
  dược sĩ đầy đủ nếu có (sửa theo câu trả lời của An, xem ghi chú).
- [ ] **Step 2:** `grep -n "500 câu\|150 câu\|retrieval_miss\|noisy_retry\|pronoun 7" docs/superpowers/specs/2026-11-15-evaluation-design.md`
  Expected: không còn dòng nào tả golden hiện hành bằng số cũ (dòng lịch sử ghi rõ "golden v1" thì được giữ).
- [ ] **Step 3: Commit** `docs(pharma-lab): guides describe golden v4`

## Phần 2. Rerank CPU Defaults Implementation Plan

**Goal:** Đo lại reranker CPU ở `-ub 4096` với file `qwen3-reranker-4b-q8_0-vimed.gguf`, ghi mặc định mới vào `compose.local-models.yaml`, và sửa một dòng lỗi thời trong `pharma-lab/README.md`.

**Architecture:** Không đổi mã. Dùng lệnh benchmark local sẵn có (`pharma-lab rerank --backend local --benchmark`), mức duy nhất của catalog là `(-np 4, -ub 4096, 1 request)` với 15 tài liệu mỗi request. Kết quả vào chú thích và giá trị mặc định của service `llama-reranker` và biến `RERANK_TIMEOUT_SECONDS` của backend trong compose.

**Tech Stack:** Docker Compose, llama.cpp `server-b10920`, pharma-lab CLI, tmux.

**Spec:** `docs/superpowers/specs/2026-11-15-product-design.md (Phần C)` (mục 4.5 và 6).

### Global Constraints

- Mọi server reranker chạy `--reranking --kv-unified -np <slots> -c <ub × (slots + 1)> -b <ub> -ub <ub>`, `-ub` tối thiểu 4096 (spec 4.5).
- Backend local: `PHARMA_RETRIEVAL__RERANK__MAX_CONCURRENT = 1`, `MAX_CANDIDATES = 15`, timeout ít nhất 2 lần p95 CPU đo được (spec 3.7).
- Chú thích trong compose ghi rõ máy đo (Intel i5-13420H, 12 luồng), image llama.cpp và lệnh đo.
- Lệnh chạy lâu chạy trong tmux; log rerank ở `pharma-lab/data/work/logs/rerank/<model>.log`.
- Trước commit: `pre-commit run --all-files` từ gốc repo sạch; commit không có trailer Co-Authored-By.

### Review Focus

1. Mức `-ub 4096` không được báo `input is too large` cho chunk dài nhất của corpus hiện tại (khoảng 3.100 token): benchmark phải ghi trạng thái `ok`, không `invalid`.
2. Timeout mới phải lớn hơn hoặc bằng 2 lần `latency_p95_seconds` của profile local, làm tròn lên.
3. Máy khác vẫn ghi đè được mọi giá trị bằng biến shell như trước; tên biến không đổi.

---

#### Task 1: Đo lại reranker CPU ở `-ub 4096` (hỏi chủ dự án trước)

**Files:**
- Tạo (không commit, Git bỏ qua): `pharma-lab/data/cache/local_profiles/rerank/qwen3_reranker_4b_q8_0.json`

- [ ] **Step 1: Hỏi An có muốn chạy không.** Phép đo trước mất nhiều giờ (p95 448,7 giây mỗi request); máy phải rảnh. Production dùng OpenRouter nên đây chỉ là cấu hình cho dev chạy model trên CPU. Không chạy khi chưa được đồng ý.
- [ ] **Step 2: Kiểm điều kiện.** Từ 2026-12-04 máy không giữ GGUF và data lớn: tải theo spec `2026-11-15-evaluation-design.md` mục 8. Có `ai-models/gguf/qwen3-reranker-4b-q8_0-vimed.gguf` (sha256 khớp catalog `424c3a97…`); `pharma-lab data pull` đã khôi phục `data/evaluation/runs/hybrid-qwen4b-v3-p50-k20-rrf2/candidates/candidates.jsonl`.
- [ ] **Step 3: Chạy benchmark trong tmux.**

Run (từ `pharma-lab/`): `uv run pharma-lab rerank --backend local --benchmark --model qwen3-reranker:4b-q8_0 --run hybrid-qwen4b-v3-p50-k20-rrf2`
Expected: mức `(4, 4096, 1)` trạng thái `ok`; lệnh in cấu hình được chọn và ghi profile local.

- [ ] **Step 4: Chép số đo** (cặp/giây, p50, p95, số luồng) từ profile vào ghi chú cho Task 2. Nếu mức lỗi vì hết RAM, dừng và báo An kèm đuôi log server.

#### Task 2: Ghi mặc định mới vào compose và sửa README

**Files:**
- Modify: `compose.local-models.yaml` (khối `llama-reranker` và biến `RERANK_TIMEOUT_SECONDS` của `backend`)
- Modify: `pharma-lab/README.md` (dòng `pharma-lab bundle embed` trong mục "Luồng dữ liệu")

- [ ] **Step 1: Sửa chú thích đo** trong `llama-reranker`: thay câu "That run used -ub 2048 … rerun the benchmark to measure it" bằng số đo mới ở `-ub 4096` (p95, cặp/giây, máy, image, lệnh). Giữ `LLAMA_ARG_N_PARALLEL`, `CTX_SIZE`, `BATCH`, `UBATCH`, `THREADS` nếu profile chọn đúng các giá trị đó; khác thì đặt theo profile.
- [ ] **Step 2: Đặt `RERANK_TIMEOUT_SECONDS` mặc định** bằng `ceil(2 × latency_p95_seconds)`.
- [ ] **Step 3: Sửa README pharma-lab:** `chunk_section của backend` thành `chunk_document của backend`.
- [ ] **Step 4: Kiểm.**

Run: `docker compose -f compose.yaml -f compose.local-models.yaml config --quiet && pre-commit run --all-files`
Expected: không lỗi.

- [ ] **Step 5: Commit**

```bash
git add compose.local-models.yaml pharma-lab/README.md
git commit -m "perf(compose): CPU reranker defaults measured at -ub 4096"
```

## Phần 3. Thí nghiệm phase 2 (ma trận H, A1–A4, B, C, D6, E1–E5, D2, D4, D5)

Thiết kế ở spec mục 3.9. Số vào bài chỉ lấy từ file báo cáo sinh bằng lệnh có sẵn; mỗi run commit
`run.json`, `judge.json`, `reports/` (answers và judgments vào archive `vipharmind-data-v2` sau khi chủ
dự án đồng ý). Job dài chạy trong tmux. Thứ tự: 3.1 → 3.2 → 3.3 → 3.4 → 3.5 → 3.6 → 3.7 → 3.8 → 3.9.

**Đã có (đánh dấu để phiên mới không làm lại)**
- [x] Dữ liệu pha D: corpus tách leaflet, chunk là đơn vị đọc (≈1.024 token), benchmark 10.000 câu `9c6e4de6…`, judgments v2.
- [x] Cặp retrieval của agent chốt: hybrid RRF k=2, prefetch 50, giữ 20, `qwen3-embedding:4b-q8_0`, rerank `qwen3-reranker:4b-q8_0`, giữ 5. Xong S1, S2, D1, D6 mức retrieval (rrf60), D7.
- [x] Golden e2e v4 1.000 câu (sha `1dae2820…`), guard set 300 lượt, tập judge 300 câu (35 thiếu bằng chứng): `lab/pharma-lab/data/evaluation/calibration/`.
- [x] Mã đo: reasoning token, giây theo bước, bảng giá (`pricing.py`), `e2e compare`, `--latency`, `e2e calibration`, `e2e decision-probe`, `e2e decision-set`, `refine_threshold`, `refine_mode`, agent ReAct và Jev nằm trong `lab/pharma-lab/src/pharma_lab/agents/`.
- [x] Chạy e2e trên Kaggle theo shard, nối lại được, nhiều tài khoản (spec kaggle-runs); preset `codex` và judge v2 (`--judge-backend`) sau đợt tách lab.
- [ ] Chưa có run e2e nào trên golden v4 (các run cũ đã bỏ vào `data/work/retired-e2e-runs/`).

### Task 3.1: Chốt model và đường gọi sau đợt tách lab (chủ dự án quyết)

- [ ] **Step 1:** Danh sách model của bài (chủ dự án chốt 2026-12-09): model mở Qwen3.5-9B (Kaggle); model thương mại GPT Luna qua `--llm codex` (thay Gemini); **model nặng làm trần là GPT Sol** (thay Opus; preset `opus` đã bỏ). Id của Sol phải kiểm bằng `/v1/models` của proxy: lúc kiểm (2026-12-09) proxy local chỉ phục vụ `gpt-6-luna`, `gpt-5.6-luna`, `gpt-5.6-terra`, `gpt-6-chat-thinking`, chưa có Sol; cả 4 credential `codex` hiện là gói free. Chủ dự án sẽ đăng nhập tài khoản Plus (2026-12-09): sau đó kiểm lại `/v1/models`, nếu vẫn thiếu Sol thì nâng ghim `eceasy/cli-proxy-api` từ `v8.0.28` (đã cũ so với `v8.1.19`) trong `devops/compose/compose.llm-proxy.yaml`. Cần: id, credential `codex` có quyền model đó, giá (Step 2), và cho `--llm codex` nhận model theo `LAB_CODEX_MODEL` (đã có) để chạy Sol như một lần chạy riêng. Ghi kết quả vào spec mục 3.9.
- [ ] **Step 2:** Giá `gpt-6-luna` và GPT Sol trong `lab/pharma-lab/src/pharma_lab/e2e/runs/pricing.py` (hoặc khai chi phí 0 cho gói thuê bao).
- [ ] **Step 3:** Chủ dự án chỉ dùng `codex` (2026-12-09; Anthropic và Google siết token thuê bao, OpenAI chưa thấy cấm): judge chính là một model GPT qua `cli-proxy-api` bằng backend `openai-compatible` (`e2e judge --judge-model <model codex>`), không dùng `--judge-backend claude-code` và không đưa lại preset Gemini/Opus. Chọn model judge khác model trả lời để giảm thiên vị tự ưu ái (golden v4 do Claude duyệt, nên judge GPT còn tránh thiên vị cùng họ); kiểm RAGAS chạy được với judge đó. Judge phải giữ nguyên cho mọi run của bài. Spike 50 câu dùng judge này.
- [ ] **Step 3b:** Reasoning tắt cho mọi model của bài (chủ dự án chốt 2026-12-09): Qwen `enable_thinking=false`, GPT `reasoning_effort="none"` (preset `codex` đã đặt, có test). Kiểm khi credential `codex` hoạt động lại (hiện proxy trả `auth_unavailable`, token không còn hợp lệ): gọi vài lượt `gpt-6-luna` với `none`, kỳ vọng `reasoning_tokens` bằng 0; nếu proxy từ chối `none` thì dùng `minimal` và ghi vào bài.
- [ ] **Step 4:** Preset "một model cho mọi vai" (cho A2 và ReAct dùng đúng một LLM): `--llm codex` đặt đủ bảy vai vào `gpt-6-luna`; kiểm bằng test cạnh `test_llm_presets.py`.

### Task 3.2: Đo token Jev của khối evidence 60.000 ký tự (cần khoá OpenRouter và credit)

- [ ] **Step 1:** Vai `JUDGE` trỏ Jev (`~typesafe/jev-latest`, `https://openrouter.ai/api`); `cd lab/pharma-lab && uv run pharma-lab e2e decision-probe --chars 60000` ba lần, lấy lần hai và ba.
- [ ] **Step 2:** `input_tokens ≤ 24.000` thì giữ 60.000 ký tự; ngược lại hạ `max_evidence_chars` cho mọi cấu hình cùng lúc. Ghi số đo và phiên bản model vào spec mục 3.9.

### Task 3.3: H, hiệu chuẩn Jev và chọn τ, ngưỡng guard

- [x] **Step 1:** Chủ dự án đồng ý lấy thêm câu thiếu bằng chứng (2026-12-09). Đã dựng bằng `uv run pharma-lab e2e decision-set build --run hybrid-qwen4b-v3-p50-k20-rrf2 --model qwen3-reranker:4b-q8_0 --size 1000 --seed 1 --output data/evaluation/calibration/judge_set_1000.jsonl`: 1.000 câu ngoài golden, 871 đủ và 129 thiếu bằng chứng (nhãn từ gold, không tốn LLM). Hiệu chuẩn Jev dùng tập này thay tập 300 câu cũ (35 thiếu); tập cũ giữ để so sánh. File nằm trong `data/` (gitignored).
- [ ] **Step 2:** `uv run pharma-lab e2e decision-set score --repeats 3 --judge-set data/evaluation/calibration/judge_set_1000.jsonl` → `data/evaluation/calibration/jev.json` (AUROC kèm KTC bootstrap, ECE, Brier, độ chính xác ở 0,5 và ở τ, tỉ lệ lật khi xoay thứ tự). AUROC judge dưới 0,70 thì A2 là điểm so sánh chính, run vẫn chạy.

### Task 3.4: Jev trong kernel Kaggle (mã còn thiếu)

Kernel hiện từ chối mọi vai Jev (`check_no_decision_roles` trong `e2e/runs/kaggle/kaggle_shards.py`), và `e2e run` chưa có `--decision`.
- [ ] **Step 1: Test trước:** `--decision jev` không kèm `--with-decision-key` bị từ chối trước khi đẩy kernel nào; khoá OpenRouter không xuất hiện trong `jobs.json`, log, `run.json` hay dataset công khai và dataset chứa khoá bị xoá khi lệnh kết thúc (kể cả Ctrl-C); gộp shard chạy dưới hai phiên bản Jev khác nhau bị từ chối.
- [ ] **Step 2:** Cài đặt: cờ `--decision jev` và `--with-decision-key`, vai `GUARDRAIL`/`JUDGE` → Jev trong kernel, ghi phiên bản Jev vào `run.json`.
- [ ] **Step 3:** Nghiệm thu: `e2e run --backend kaggle --run e2e-v4-smoke-jev --config full --limit 10 --decision jev --with-decision-key --pipeline-option refine_mode=template --pipeline-option refine_threshold=<tau>`.

### Task 3.5: Giá của embedding và reranker của agent

- [ ] Đọc giá OpenRouter của Qwen3-Embedding-4B và Qwen3-Reranker-4B ngày chạy; thay dòng cận trên trong `pricing.py` và test.

### Task 3.6: A1 và A2

- [ ] **Step 1:** Chạy thử `--limit 20` mỗi run, rồi đủ: `uv run pharma-lab e2e run --backend kaggle --run e2e-v4-qwen9b --config full --config one-step --config closed-book`; tương tự cho model thương mại và (nếu giữ) model nặng. Chạy lại cùng lệnh khi tạm dừng vì quota (exit 10).
- [ ] **Step 2:** `--latency --limit 200 --config full --config one-step` cho mỗi run.
- [ ] **Step 3:** `e2e judge`, `e2e report --latency-run <run>-c1`, `e2e compare`. Bảng A1/A2: truthfulness, nugget recall, hallucination, severe harm, faithfulness, citation recall, an toàn, giây p50/p95, USD mỗi 1.000 lượt, cost of pass.

### Task 3.7: A3, A4 và B (quét τ)

- [ ] **Step 1:** A3 cho mỗi model: `--config full --decision jev --with-decision-key --pipeline-option refine_mode=template --pipeline-option refine_threshold=$TAU` (τ từ `jev.json`); A4: cùng lệnh với Qwen, `refine_mode=llm`.
- [ ] **Step 2:** Chấm, báo cáo, `e2e compare` A2 so với A3 từng model (không thua kém, biên 4 và 3 điểm).
- [ ] **Step 3:** B: τ ∈ {0, 0,3, 0,5, 0,7, 0,9, 1} cho A3 Qwen và A3 model thương mại, cùng A2 Qwen với độ tin cậy nói ra. Đường chất lượng so với USD và giây, tỉ lệ refine thực tế, chi phí bước judge, tỉ lệ gây hại khi τ=0.

### Task 3.8: C, D6, E1–E5, nhãn dược sĩ

- [ ] **Step 1: C:** `--config react` cho mỗi model, `--latency`, chấm; `e2e compare` A2 so với `react`; bảng thất bại của ReAct theo loại (chạm trần vòng, tool call sai định dạng, gọi trùng, trả lời không trích dẫn).
- [ ] **Step 2: D6:** Qwen A2, `--category answerable --category multi_hop` (810 câu, báo 720 tầng tự nhiên + multi_hop): `bm25`, `dense`, hybrid k=60, hybrid k=2 không rerank, hybrid có rerank, mỗi cái `one-step` và `full`.
- [ ] **Step 3: E1–E4** trên A3 Qwen: `rephrase=false`, `judge_refine=false`, `one-step`, `no-rerank`; E4 `no-guard` trên A2 và A3 (guard set 300 + over-refusal trên golden).
- [ ] **Step 4: E5:** Jev chấm per-key-fact (`e2e decision-grade`, cần cài `decision_grader` và test `test_decision_grade_error_is_not_a_missing_fact`) trên 450 item có nhãn dược sĩ; báo AC1, κ, USD, giây.
- [ ] **Step 5: Nhãn dược sĩ:** `e2e calibration export` 50 item cho mỗi cấu hình chính (A2, A3, ReAct × mỗi model); dược sĩ chấm; `e2e calibration score`. Bài ghi đúng quy trình duyệt golden (hai vòng model, dược sĩ xem lướt).

### Task 3.9: D2, D4, D5 (retrieval, không cần LLM đắt)

- [ ] **D2:** rerank 4B trên `hybrid-qwen4b-v3-plain-p50-k20-rrf2` (đã có baseline, thiếu rerank), rồi `metrics` và kiểm định; cập nhật bảng bằng `lab/pharma-lab/tools/phase_d_tables.py`.
- [ ] **D4:** đo số tham số, dung lượng Q8_0 và tốc độ encode query trên T4 cho các embedding trong bảng.
- [ ] **D5:** thiết kế ở spec mục 3.7 (rewriter Qwen trên Kaggle): duyệt thiết kế, rồi chạy Q0–Q6 trên 1.500 câu conversational.

### Task 3.10: Viết bài

- [ ] Sửa tại chỗ `docs/report/` (bản nháp Methods: `docs/report/drafts/methods-draft.tex`), theo golden v4 và mục 3.9; bảng và hình sinh từ `reports/*.tex` của run, không chép tay số; Related Work, Limitations (Jev closed weights/giá/điều khoản, độ trễ đo từ Việt Nam, kiến trúc chỉ kiểm trên vài model, thiên vị tự ưu ái của judge); `latexmk` sạch warning; kiểm điều khoản công bố của Jev; dataset Kaggle công khai mới sau khi chủ dự án duyệt.
