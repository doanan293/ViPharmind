# Lab / production split: trạng thái và việc còn lại

Spec: `docs/superpowers/specs/2026-12-09-lab-production-split-design.md`. Nhánh `v2.0.0`, chưa push. Plan
chi tiết ban đầu (27 task) nằm trong git history; file này chỉ giữ trạng thái và việc còn lại để phiên mới
đọc là làm tiếp được.

## Các spec/plan còn lại trong `docs/superpowers/`

- Phase 2, thực nghiệm (giữ nguyên, chưa làm hết): xem mục "Phase 2" bên dưới.
- Thiết kế sản phẩm để tham chiếu: `specs/2026-11-15-{backend-agent-api,corpus-data-pipeline,frontend,product-accounts-orgs}-design.md`
  (phần đã đổi có dòng "được thay bởi" ở đầu). Luật kiến trúc chung: `docs/engineering-guide.md`.
- Các spec/plan đã xong và lỗi thời đã xoá; xem lại bằng `git log --diff-filter=D -- docs/superpowers`.

## Đã xong (code)

27 task, mọi check xanh ở lần chạy cuối (backend 954 test/97,35%; lab 1542; frontend 526/93,76%;
`pytest devops` 13; `pre-commit run --all-files`). Một review cuối bằng model mạnh nhất đã sửa xong.

| Giai đoạn | Nội dung | Commit chính |
|---|---|---|
| 1. Lab tự chạy | bundle/chunker, LLM client, retrieval không Postgres, agents, kernel Kaggle, run identity v2 + migrate | `a1708700` … `4ebfb2c6` |
| 2. Bundle v2 | lab xuất v2, `bundle embed --backend openrouter`, backend import v2, preflight ước tính | `bb96cf65` … `956d61c6` |
| 3. Hợp đồng | lab không import `pharma_agent` | `a911cdc0` |
| 4. Backend gọn | gỡ ReAct, SystemOne, ablation, mode dense/bm25 | `d2238826` … `0420d908` |
| 5. Bố cục lab | packages theo luồng, `experiments/`, guides | `3995a706` … `784231fa` |
| 6. Sửa review | A–D backend (`4626a110` … `e32d089a`), frontend (`eb2b3af9` … `9f9b52e6`) | |
| 7. Codex + judge v2 | preset `codex`, `JudgeBackend`, token Claude Code | `04de7c56`, `a0c42537`, `476f0f91` |
| 8. Docs, final | README, runbook, supersede headers, sửa theo review cuối | `0f83add0`, `34ef89a6` |

## Việc còn lại

**Cần chủ dự án**
- [ ] Credit OpenRouter, rồi: `cd lab/pharma-lab && uv run pharma-lab bundle embed --bundle data/corpus/formulary --backend openrouter --model qwen/qwen3-embedding-8b --dimension 4096`, sau đó import production theo `devops/README.md` (chưa có vector 8b production; PR/ghi chú phải nói rõ).
- [ ] Giá `gpt-6-luna` trong `lab/pharma-lab/src/pharma_lab/e2e/runs/pricing.py` (hoặc xác nhận chi phí 0 cho gói thuê bao); nếu không báo cáo chi phí báo "chưa có giá".
- [ ] Xoá biến Vercel không còn dùng (danh sách: `devops/vercel/sync_env.py` báo biến không còn quản lý); đảm bảo `THEME_COOKIE_SECRET` có trong môi trường **build** của Vercel.
- [ ] Quyết: xoá `run.v1.json` và lệnh `data push` cũ; commit các `run.json` đã migrate (nếu chưa).
- [ ] Công bố nhánh: `git push` và PR do chủ dự án làm.

**Kiểm chưa chạy được (cần stack hoặc run)**
- [ ] Import thử `corpus.py import lab/pharma-lab/data/corpus/formulary --collection formulary --publish` vào stack local có release v1: mong đợi `to_embed 0` và cùng tập chunk id; import vào Qdrant trống không gọi endpoint embedding (với vector 8b).
- [ ] Frontend Playwright e2e (`npm run test:e2e` cần stack), build Docker image frontend (`devops/docker/frontend.Dockerfile`).
- [ ] Spike judge `claude-code` 50 câu: cần một run mới có answers (run `e2e-smoke-react` dùng golden không còn lưu). Lệnh và bảng đo ở `lab/pharma-lab/docs/guides/judge-spike.md`. Sau spike: viết lại prompt judge v2 theo `docs/prompting-instruction.md`.

**Việc nhỏ đã hoãn (không chặn)**
- [ ] `scripts/check.py` nên dùng lại `corpus_check`; `count_release` dùng `exact=False`; log lỗi chưa map kèm `exc_info`; phần bằng chứng mất khi tải lại sau lỗi giữa câu trả lời.
- [ ] Sau khi đổi model embedding phải publish lại mọi collection (alias di chuyển sang collection mới, rỗng đến lúc đó): ghi vào runbook vận hành.
- [ ] Frontend: modulepreload cho chunk ngôn ngữ; `build-output.test.ts` build vào thư mục tạm; theme mirror cookie dùng Cookie Store API (Safari ≥ 18.4, Firefox ≥ 140), trình duyệt cũ chỉ còn cookie ký.
- [ ] Mặc định llama.cpp trong settings/compose cho local và demo (chỉ chạy cục bộ), xác nhận chi phí cho publish kích hoạt qua API.
- [ ] Kiểm `reasoning_effort="low"` cho GPT Luna trên proxy.

## Phase 2: thực nghiệm (chạy tiếp sau khi tách xong)

Không thuộc plan này, giữ nguyên: `specs/2026-11-15-evaluation-design.md` (§3.5 ablation, §3.7 D5, §8 dữ liệu),
`plans/2026-11-15-evaluation-remaining.md`, `specs/2026-11-15-kaggle-runs-design.md` +
`plans/2026-11-15-kaggle-runs-followups.md` (nghiệm thu `--judge` với job thật, dọn dataset Kaggle),
`plans/2026-11-15-rerank-cpu-defaults.md` (đo reranker CPU), `specs/2026-12-08-research-findings.md`. Thứ tự đã
chốt: A1, A2 → A3, A4 → B → C → D6, E; thêm D2, D4, D5 của bài mở rộng. Dữ liệu: `data pull` từ Kaggle
`doanvanan0209/vipharmind-data-v2`; kiểm bằng `cd lab/pharma-lab && uv run python tools/check_readiness.py`.

## Chạy lại các check

```bash
cd services/backend && uv run ruff check . && uv run ruff format --check . && uv run pyrefly check --min-severity warn && uv run lint-imports && uv run pytest -m "" --cov=src --cov-fail-under=80 -q
cd services/frontend && npm run check && npm run typecheck && npm run test:coverage && npm run api:check
cd lab/pharma-lab && uv run ruff check src tests && uv run ruff format --check src tests && uv run pyrefly check --min-severity warn && uv run lint-imports && uv run pytest -q
uv run pre-commit run --all-files && uv run pytest devops -q   # từ thư mục gốc
```
