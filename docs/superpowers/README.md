# Specs và plans

Đọc file này trước. Mỗi dòng ghi trạng thái.

## Đang làm

| File | Trạng thái |
|---|---|
| `plans/2026-12-09-lab-production-split.md` | Code xong; còn danh sách việc của chủ dự án và kiểm chưa chạy được. **Bắt đầu từ đây.** |
| `specs/2026-12-09-lab-production-split-design.md` | Thiết kế đã thực hiện: ranh giới lab/production, bundle v2, đường gọi model, judge v2. |

## Phase 2: thực nghiệm (giữ nguyên, chưa làm hết)

| File | Nội dung |
|---|---|
| `specs/2026-11-15-evaluation-design.md` | Benchmark retrieval, golden e2e v4, ablation, D5, harness e2e. |
| `plans/2026-11-15-evaluation-remaining.md` | Sửa hai guide của pharma-lab cho khớp golden v4. |
| `specs/2026-11-15-kaggle-runs-design.md`, `plans/2026-11-15-kaggle-runs-followups.md` | Chạy e2e trên Kaggle; việc còn lại: nghiệm thu `--judge`, dọn dataset. |
| `plans/2026-11-15-rerank-cpu-defaults.md` | Đo lại reranker CPU, ghi mặc định vào `compose.local-models.yaml`. |
| `specs/2026-12-08-research-findings.md` | Tóm tắt nghiên cứu mà code, spec và bài báo còn dựa vào. |

## Thiết kế sản phẩm (tham chiếu, có dòng "được thay bởi" ở đầu phần đã đổi)

`specs/2026-11-15-backend-agent-api-design.md`, `corpus-data-pipeline-design.md`, `frontend-design.md`,
`product-accounts-orgs-design.md`. Luật kiến trúc chung: `docs/engineering-guide.md` (kiểm bằng test và lint).

Các spec/plan đã xong và lỗi thời (clean-and-optimize, frontend-standard-and-reuse, repo-standardization,
architecture-rules) đã xoá; xem lại bằng `git log --diff-filter=D -- docs/superpowers`.
