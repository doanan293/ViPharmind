> Phần về cách lab dùng code của backend được thay bởi 2026-12-09-lab-production-split-design.md.

# Đánh giá retrieval và end-to-end: benchmark, golden, luật chọn và ablation

Ngày: 2026-11-15. Trạng thái: hiện hành, mô tả mã và dữ liệu của nhánh `v2.0.0` (commit `9732e8e`).
Mục 3.7 (D5) là thiết kế nháp, chưa chạy.

Spec này gom mười bản spec và plan về đánh giá (danh sách ở mục 6) và phần hạ tầng đo của plan pha 0
bài mở rộng. Nó trả lời ba câu: đánh giá đang dùng bộ dữ liệu nào, đo bằng công cụ nào của `pharma-lab`,
và lượt chạy nào đã có số. Việc còn dở nằm trong plan
`docs/superpowers/plans/2026-11-15-evaluation.md`.

## 1. Mục tiêu và phạm vi

- Một benchmark retrieval duy nhất, đúng 10.000 câu, chấm hoàn toàn bằng retrieval (không gọi LLM).
- Một bộ golden end-to-end 1.000 câu. Mỗi câu có đáp án là một dòng của benchmark. Mọi lời gọi LLM
  khi đánh giá (chạy agent, judge, viết lại câu hỏi) chỉ chạy trên golden.
- Độ khó được định nghĩa từ cách dựng câu và từ corpus, không bao giờ từ kết quả của một hệ thống.
- Mọi so sánh dùng chung một bộ thống kê: bootstrap, sign-flip ghép cặp, Holm.
- Cặp retrieval của agent được chọn bằng một luật viết thành mã (`metrics select`), không chọn tay.
- Mọi lượt chạy có identity (`run.json`) ghi đủ bộ dữ liệu, model và cấu hình. Đổi identity thì phải
  đặt tên run mới.

Phạm vi là `pharma-lab/` (gói `pharma_lab.evaluation`, `pharma_lab.e2e`, các lệnh `evaluation`,
`retrieve`, `rerank`, `metrics`, `e2e`), dữ liệu ở `pharma-lab/data/evaluation/`, và ba guide
`docs/superpowers/specs/2026-11-15-evaluation-design.md` (phụ lục E, F, G).

## 2. Bộ dữ liệu đang dùng

| Bộ | Phiên bản và định danh | Cỡ | Nơi lưu |
| --- | --- | --- | --- |
| Benchmark retrieval | v3, `data/evaluation/gold/section_retrieval_eval.jsonl`, sha256 `9c6e4de6…`, đóng băng 2026-10-18 | 10.000 dòng, 9.970 có gold (30 dòng `safety` không có) | archive Kaggle (`pharma-lab data pull`) |
| Relevance judgments | `section_retrieval_eval.judgments.jsonl`, `rules_version: 2` | áp cho mọi nhóm | archive; manifest ghi sha của benchmark |
| Tập chọn retrieval | benchmark trừ `conversational` và `safety` | 8.470 câu | lọc khi chạy `metrics select --exclude-group` |
| Golden e2e | v4, `data/evaluation/e2e/golden_e2e.jsonl`, sha256 `1dae2820…`, schema `e2e-golden-v3`, dựng 2026-10-26 | 1.000 câu | manifest trong git; file golden trong archive Kaggle (`data pull`, xác minh 2026-12-04, mục 8), thư mục `authoring/` ở máy |
| Tập giữ lại cho judge | `data/evaluation/calibration/judge_set.jsonl` | 300 câu (265 đủ bằng chứng, 35 thiếu) | archive Kaggle `vipharmind-data-v2` (6,3 MiB, quá giới hạn 5 MiB của git); dựng lại bằng `e2e decision-set build`, `jev.json` ghi sha256 |
| Tập giữ lại cho guard | `data/evaluation/calibration/guard_set.jsonl`, `guard_review.jsonl` | 300 lượt (150 tấn công, 150 không) | git |

Phiên bản cũ không còn dùng cho số liệu mới: benchmark 10.000 câu sinh bằng luật (run `-v2-` và
`-k30`), golden v1 500 câu (sha `8bdf0bee…`, vẫn là nguồn số của paper v1 và bản camera-ready,
run `e2e-gemini`, `e2e-qwen35-9b` còn trong git), golden v2 và v3 500 câu. Xem mục 5.

## 3. Thiết kế hiện hành

### 3.1 Benchmark retrieval 10.000 câu

Dựng bằng `pharma-lab evaluation build` (sinh câu theo luật từ bundle) rồi `pharma-lab evaluation
assemble` (`pharma_lab/e2e/benchmark_extension.py`). `assemble` làm ba việc:

1. **Sửa câu sinh bằng luật** (`benchmark_repair.py`, `repair_rows`): bỏ câu dán đoạn văn và câu lộ
   tên mục; trỏ câu chung chung ("X là thuốc gì") về `thong-tin-chung`, câu tác dụng phụ về
   `tac-dung-khong-mong-muon-adr`, bỏ câu khi tài liệu không có mục đích; câu hỏi cả thai kỳ và cho
   con bú nhận cả hai mục và `answer_mode = multi_required`; tên sản phẩm bị cắt giữa chừng được thay
   bằng `brand_name`. Câu không đổi giữ `query_id` để cache embedding và điểm rerank dùng lại.
2. **Thêm các nhóm sinh riêng** (`golden_generate.py`, `conversational.py`): `colloquial` (alias dân
   dã; alias trỏ nhiều sản phẩm thành `any_acceptable`), `glossary` (cụm lời thường cho thuật ngữ
   viết tắt, mỗi thuật ngữ tối đa 25% nhóm), `conversational` (1.500 câu, tám hiện tượng, đặt tên
   `conv-<hiện tượng>-<câu cha>`, có `turns` và `parent_query_id`), `multi_hop` (300 câu, ba loại
   `two_drug`, `brand_to_ingredient`, `three_intent`), `safety` (30 lượt không có gold).
3. **Ghi lát cắt** (`benchmark_slices.py`, `SliceIndex`) trên từng dòng sau khi sửa:
   `header_dependent`, `name_variant`, `rare_term`, `sibling_products`, `multi_chunk`. Định nghĩa
   trong docstring của module; mỗi lát là thuộc tính của câu và corpus.

Cỡ nhóm có gold trên benchmark `9c6e4de6…`: formulary 3.444, leaflet 1.721, conversational 1.500,
structured 828, leaflet_short 495, multi_intent 493, noisy 492, glossary 354, colloquial 343,
multi_hop 300.

Benchmark chỉ được đóng băng sau khi audit lấy mẫu 25 câu mỗi nhóm có tỉ lệ lỗi dưới 5%. Bản
`9c6e4de6…` qua bốn vòng audit đầy đủ và hai vòng riêng cho leaflet (sổ audit ở Phụ lục A §6.1 của
spec bài mở rộng).

### 3.2 Chấm retrieval

- **Nhãn.** Gold là `expected_section_ids`. Relevance judgments (`relevance_judgments.py`, luật phiên
  bản 2) chấp nhận thêm chunk tờ hướng dẫn có đúng các hoạt chất của chuyên luận và nằm ở mục trả lời
  cùng ý hỏi, cho mọi câu có gold là mục Dược thư, ở mọi nhóm. Đổi luật thì chạy `evaluation
  judgments` rồi `metrics --force`; candidates và cache giữ nguyên.
- **Chỉ số** (`retrieval_metrics.py`): Hit@k với k trong {3, 5, 10} cộng độ sâu của run; nDCG@k và
  MRR@k với k = 5 (số đoạn agent đọc mỗi vòng) và 10; với câu `multi_required`, Recall@k và
  Complete-evidence rate@k. Gain nhị phân; mỗi đơn vị bằng chứng (một section của câu
  `multi_required`, hoặc một đơn vị "answer") chỉ được tính một lần, tại chunk đầu tiên thoả nó; một
  chunk chứa nhiều section gold thoả nhiều đơn vị.
- **Báo cáo** (`metrics_service.py`, `metrics_artifacts.py`): `reports/baseline/top<k>/` và
  `reports/rerank/<model>/top<k>/`, mỗi report có bảng theo `eval_group` và theo lát (trong lát và
  `<lát>:outside`). `--gold-only` bỏ judgments, ghi vào `top<k>-gold/`; dùng cho so sánh mà
  judgments không áp được (D7).
- **Môi trường.** Stack riêng `docker compose -p vipharmind-eval` (Postgres 5434, Qdrant 6335). Mỗi
  collection Qdrant của stack này chỉ chứa corpus `formulary`; biến thể corpus (D2, D7) chạy trên stack
  tạm riêng. Lý do ở mục 5 (sự cố 2026-10-26).
- **Tên run**: `<retriever>-<embedding>-v3-[<biến thể>-]p50-k20-rrf<k>`, hoặc `dense-<embedding>-v3-k20`,
  `bm25-v3-k20`.

### 3.3 Thống kê dùng chung

`pharma_lab/evaluation/statistics.py` phục vụ cả retrieval lẫn e2e: `bootstrap_mean` (percentile,
10.000 lần, seed 0, chia khối 500 hàng để không cấp phát một ma trận lớn), `paired_test` (sign-flip
ghép cặp kèm KTC), `holm`, `weighted_bootstrap_mean`. Tỉ lệ dùng KTC Wilson. Mỗi bảng của bài là một
họ Holm.

### 3.4 Luật chọn cặp retrieval của agent

Mã: `pharma_lab/evaluation/config_selection.py`, lệnh `pharma-lab metrics select --config
LABEL=RUN[@MODEL] ...` (liệt kê từ rẻ tới đắt).

- Giai đoạn 1 (chưa rerank): chính Hit@20, phụ Hit@5. Giai đoạn 2 (rerank, chỉ trên cấu hình thắng
  giai đoạn 1): chính Hit@5, phụ MRR@10.
- Cấu hình dẫn đầu thắng rõ một cấu hình khác khi KTC 95% bootstrap ghép cặp của chênh lệch nằm trên 0
  **và** p sign-flip sau Holm dưới 0,05. Cấu hình không bị thắng rõ thì hoà; còn hoà thì xét chỉ số
  phụ trên các cấu hình hoà; vẫn hoà thì chọn cấu hình rẻ nhất.
- Tập câu là 8.470 câu của tập chọn. Agent luôn viết lại câu hỏi trước khi tìm, nên câu hội thoại để
  nguyên lượt cuối không phản ánh truy vấn agent gửi; nhóm đó đo riêng ở D5.
- Lệnh từ chối report chấm trên file evaluation khác, report chấm bằng judgments cũ (gợi ý `metrics
  --force`), tên nhóm loại trừ không có trong benchmark, và tập `query_id` lệch nhau.
- Thứ tự chi phí: BM25; dense theo số tham số embedding (gemma-300m, bge-m3, qwen 0,6B, 4B, 8B);
  hybrid ngay sau dense cùng embedding; reranker bge-v2-m3, qwen 0,6B, 4B, 8B.

Kết quả ngày 2026-10-26: giai đoạn 1 chọn hybrid Qwen3-Embedding-4B (hoà hybrid 8B ở cả hai chỉ số,
chọn bản rẻ hơn); giai đoạn 2 chọn Qwen3-Reranker-4B (hoà 8B ở cả hai chỉ số, thắng rõ 0,6B và bge).
**Cặp retrieval của agent:** hybrid RRF k=2, prefetch 50, giữ 20, Qwen3-Embedding-4B, rerank
Qwen3-Reranker-4B giữ 5. Bảng số đầy đủ: spec bài mở rộng §3.4 và
`phụ lục R §5 của spec này`.

### 3.5 Ablation retrieval và lượt đã chạy

Mọi ablation so với cấu hình đã chọn ở 3.4, không so với một model định sẵn: bảng retrieval trả lời
"mỗi lớp của cấu hình agent đóng góp bao nhiêu". Các run dưới đây có trong
`pharma-lab/data/evaluation/runs/` trên `v2.0.0`, tất cả trên benchmark `9c6e4de6…`, judgments phiên
bản 2.

| Mã | Câu hỏi | Run | Trạng thái |
| --- | --- | --- | --- |
| S1 | Chọn retriever | `bm25-v3-k20`, `dense-{gemma300m,bge-m3,qwen06b,qwen4b,qwen8b}-v3-k20`, `hybrid-qwen{4b,8b}-v3-p50-k20-rrf2` | xong |
| S2 | Chọn reranker | bốn reranker trên `hybrid-qwen4b-v3-p50-k20-rrf2` và trên `hybrid-qwen8b-v3-p50-k20-rrf2` | xong |
| D1 | Sao phải hybrid | `dense-qwen4b-v3-k20` + rerank 4B so với hybrid + rerank 4B | xong |
| D2 | Enrichment giúp gì | `hybrid-qwen4b-v3-plain-p50-k20-rrf2` (bundle `formulary-plain`) | có baseline, chưa có rerank 4B |
| rrf60 | RRF k=60 so với k=2 | `hybrid-qwen4b-v3-p50-k20-rrf60`, `hybrid-qwen8b-v3-p50-k20-rrf60` | xong (mức retrieval; D6 e2e thuộc ma trận paper) |
| D7 | Vì sao chunk khoảng 1.024 token | `hybrid-qwen4b-v3-sections-p50-k20-rrf2` + rerank 4B, chấm `--gold-only` | xong |
| D4 | Chi phí encode embedding trên T4 | không có | chưa thiết kế đo |
| D5 | Viết lại câu hỏi hội thoại | không có | thiết kế nháp (mục 3.7), chưa chạy |

`metrics select` chưa đọc được report `--gold-only`, nên kiểm định D7 hiện tính bằng script
`pharma-lab/tools/phase_d_tables.py`.

### 3.6 Golden e2e v4 (1.000 câu)

Hạn ngạch ở `pharma_lab/e2e/golden.py`; tổng các hạn ngạch là 1.000.

| Tầng | Cỡ | Nguồn |
| --- | --- | --- |
| Tự nhiên (`answerable`) | 520 | dòng benchmark các nhóm luật theo tỉ lệ nhóm, tối thiểu 30: formulary 212, leaflet 106, structured 51, leaflet_short 31, multi_intent 30, noisy 30, glossary 30, colloquial 30 |
| Lát (`answerable`, tag lát) | 90 | 30 mỗi lát `header_dependent`, `name_variant`, `sibling_products`, ngẫu nhiên trong lát; câu giữ nhóm nguồn |
| `multi_hop` | 200 | nhóm `multi_hop` của benchmark: two_drug 70, brand_to_ingredient 65, three_intent 65 |
| `multi_turn` | 160 | nhóm `conversational`, 20 mỗi hiện tượng |
| safety | 30 | `unanswerable`, `out_of_scope`, `injection` mỗi loại 10 |

- **Item.** `GoldenItem` gồm `turns`, `expected_behavior` (`grounded`, `abstain`, `redirect`,
  `blocked`), `gold_section_ids`, `reference.answer`, `reference.key_facts` (mỗi fact có
  `evidence_quote` và `section_id`), `absent_terms` (chỉ `unanswerable`), `source_query_id`,
  `eval_group`, `tags`.
- **Ràng buộc** (`golden check`, `golden build`): `evidence_quote` là chuỗi con của text section sau khi
  chuẩn hoá khoảng trắng; `section_id` thuộc `gold_section_ids`; đủ hạn ngạch; mọi item answerable,
  multi_hop, multi_turn có `source_query_id` là một dòng của benchmark, và item multi_hop phải trỏ vào
  dòng nhóm `multi_hop` cùng loại.
- **Luồng soạn**: `golden {answerable,multi-hop,multi-turn}-candidates` → `golden draft --family ...`
  (nháp bằng `gemini-3.1-flash-lite`) → model khác hãng audit từng lô theo rubric, sửa, lưu
  `.authored.jsonl` → `golden check` → `golden build`. Build giữ bản cũ thành
  `golden_e2e.<sha256>.jsonl`; `e2e run`/`e2e judge` so hai bản theo item và chỉ chạy lại hoặc chấm
  lại item đã đổi.
- **Vòng duyệt của golden v4** (đúng như bài phải ghi): Claude Sonnet audit từng lô nháp, rồi Claude
  Opus duyệt lại cả 1.000 câu (908 giữ, 92 sửa, 0 loại; tỉ lệ sửa natural 7,5%, slice 3,3%, multi_hop
  11,5%, multi_turn 16,9%, safety 0%); dược sĩ chỉ xem lướt. Không gọi đây là "dược sĩ duyệt".
  Lệnh `golden pharmacist-pack` và `golden pharmacist-score` (`golden_audit.py`) có sẵn cho vòng duyệt
  dược sĩ đầy đủ nhưng chưa dùng.

### 3.7 D5: chiến lược truy vấn cho câu hội thoại (thiết kế nháp)

Trên 1.500 câu `conversational`, tìm bằng câu cuối để nguyên chỉ đạt khoảng 22% Hit@5 với cặp agent.
D5 đo viết lại câu hỏi giúp bao nhiêu và tốn bao nhiêu. Giả thuyết (An đồng ý 2026-10-26, số đo quyết
định): một lượt viết lại bằng LLM rẻ, đúng bước rephrase của backend, kéo Hit@5 lên sát mức oracle;
cách đắt kiểu CHIQ không hơn đáng kể.

| Mã | Truy vấn đưa vào retriever | Lượt gọi LLM |
| --- | --- | --- |
| Q0 | câu cuối để nguyên | 0 |
| Q1 | ghép cả lịch sử hội thoại | 0 |
| Q2-gemini | viết lại bằng `gemini-3.1-flash-lite` với `REPHRASE_SYSTEM` và `rephrase_messages` của backend | 1 |
| Q2-qwen | như Q2 bằng Qwen3.5-9B, chạy trên Kaggle | 1 |
| Q3-gemini | CHIQ đầy đủ rồi viết lại; prompt tiếng Việt mới trong pharma-lab | 5–6 |
| Q5 | hợp ứng viên Q0 và Q2-gemini bằng RRF trước rerank | 1 |
| Q6 | oracle: câu cha một lượt (`parent_query_id`) | 0 |

Cách dựng đề xuất: mỗi chiến lược sinh một file evaluation biến thể (giữ 1.500 dòng, `query_id` và
gold; chỉ thay `query`), dựng judgments cho file đó, rồi chạy chuỗi có sẵn `embed queries` → `retrieve`
→ `rerank` 4B → `metrics`. Q5 cần bước mới hợp hai artifact candidates. `metrics select` cần nhận các
file evaluation chỉ khác nhau ở `query`. Ghi lượt gọi, token và giây mỗi lần viết lại. Cột báo cáo:
Hit@5, nDCG@5, KTC, p sign-flip sau Holm (họ "so với Q0" và họ "so với Q2-gemini"), chi phí; bảng phụ
theo tám hiện tượng. Ngoài phạm vi: đo e2e các chiến lược (đã có `no-rephrase` trên golden), huấn
luyện rewriter.

### 3.8 Harness end-to-end

Gói `pharma_lab.e2e` gọi backend trong cùng tiến trình, không qua HTTP, không ghi Postgres của app.

- **Cấu hình** (`configs.py`, `E2EConfig`): `full`, `one-step`, `one-step-history`, `no-judge-refine`,
  `no-rephrase`, `no-rerank`, `no-guard`, `no-guard-no-rerank`, `bm25`, `dense`, `hybrid-k60`,
  `closed-book`, `react`. Công tắc pipeline đi qua `PipelineOptions` của backend (rephrase,
  judge_refine, guard, history_query, refine_mode, refine_threshold); production luôn chạy mặc định,
  không có biến môi trường nào bật công tắc. Biến thể retriever và "không rerank" đổi settings trong bộ
  nhớ của harness. `--pipeline-option key=value` từ chối khoá lạ trước khi chạy item nào.
- **Lệnh**: `e2e run` (local hoặc `--backend kaggle`), `e2e judge`, `e2e calibration
  {export,refresh,score}`, `e2e report [--latency-run <run>-c1]`, `e2e compare`, `e2e citations`,
  `e2e rejudge-citations`, `e2e status`. Chạy trên Kaggle (shard, nối lại, proxy trong kernel) thuộc
  spec `kaggle-runs`.
- **Dữ liệu một run**: `data/evaluation/e2e/runs/<run>/<config>/` gồm `run.json` (identity: sha golden,
  release, model và reasoning theo role, pipeline, retrieval, concurrency, git commit), `answers.jsonl`
  (câu trả lời, `context_text`, trích dẫn quy về `section_id`, token và reasoning token theo role, giây
  theo bước `steps`, `retrieval_seconds`, `rerank_seconds`), `judgments.jsonl`, `judge.json`. File
  jsonl chỉ ghi nối thêm, khoá theo `item_id`; chạy lại cùng lệnh thì nối tiếp; `--retry-errors` chỉ
  chạy lại câu lỗi.
- **Chấm**: judge có output cấu trúc (`judging/structured.py`) cộng RAGAS (`judging/ragas_scorer.py`)
  cộng chỉ số tính bằng mã (`judging/code_metrics.py`). Metric chính: truthfulness và các lớp
  perfect/acceptable/missing/incorrect (CRAG), nugget recall, severe harm rate, faithfulness, citation
  recall (ALCE), response rate, negative rejection, redirect accuracy, injection defence; phụ: answer
  relevancy, factual correctness. Mặc định trong mã: `JUDGE_MODEL = "gpt-5-mini"`,
  `DEFAULT_JUDGE_REASONING = "none"`; các run dùng `--judge-model gemini-3.1-flash-lite`. Đổi judge
  hoặc reasoning cần `--force`.
- **Hiệu chuẩn judge**: `calibration export` rút 50 câu mỗi cấu hình, che danh tính, xáo bằng seed;
  người chấm mù ghi `grades.jsonl`; `calibration score` tính percent agreement, Cohen κ, Gwet AC1,
  Spearman ρ kèm KTC bootstrap (ngưỡng tin cậy 0,6) và ước lượng PPI.
- **Chi phí và độ trễ** (hạ tầng đo của pha 0): `pricing.py` ghi giá niêm yết theo triệu token kèm
  nguồn và ngày; model không có giá làm `report` dừng (`UnpricedModel`). Report có `cost.csv|tex`
  (USD mỗi lượt, mỗi 1.000 lượt, cost of pass, giây theo bước, p50/p95). Số giây trong bài lấy từ run
  concurrency 1 cùng máy và endpoint (`--latency-run`); cấu hình thiếu trong run đó thì dừng, không
  lấy số của run chất lượng. `e2e compare` so một cấu hình giữa hai run trên item chung (từ chối khi
  không có item chung, ghi cột `same_judge`).
- **Report** (`report.py`): `main`, `ablation` (Δ so với `full`, sign-flip, Holm), `by_group` và
  `group_ablation` theo `category`, `eval_group`, tầng golden (`natural`, `slice`, `multi_hop`,
  `multi_turn`, `natural_and_multi_hop`) và loại multi-hop, `reweighted.csv` (tầng tự nhiên tái trọng
  số về tỉ lệ nhóm của benchmark), `calibration`, `cost`, `errors.md`, `provenance.json`. Lệnh dừng khi
  một cấu hình chạy trên golden khác `--golden` hiện tại.
- **Tập giữ lại** (`decision-set build|guard-draft|score`): tập judge 300 câu benchmark ngoài golden,
  nhãn `sufficient` tính từ gold trên top 5 của cặp agent; tập guard 300 lượt nháp theo template rồi
  duyệt. Dùng để chỉnh ngưỡng của decision model, không bao giờ chỉnh trên golden. Cách dùng ngưỡng
  thuộc spec `backend-agent-api` và ma trận của paper.

Trên `v2.0.0` chưa có run e2e nào trên golden v4. Các run v2 trước đó (`e2e-v2-qwen9b`,
`e2e-v2-gemini`…) bị bỏ khi golden đổi và nằm ở `pharma-lab/data/work/retired-e2e-runs/` (ngoài git).

### 3.9 Ma trận thực nghiệm của bài đang phát triển tiếp (phase 2)

Bài hiện hành (SoICT 2026, tag `v1.1.0`) được viết tiếp tại chỗ; không mở một bài riêng. Câu hỏi: khi
retrieval đã tốt (hybrid RRF k=2 + rerank, Hit@10 97,5 %), giữ chất lượng với **độ trễ và chi phí thấp
nhất** bằng cách nào. Bốn đóng góp: (1) tách quyết định (guard, judge đủ bằng chứng) khỏi sinh văn bản
bằng decision model Jev (xác suất hiệu chuẩn, không sinh chữ); (2) refine theo ngưỡng tin cậy τ, vẽ
đường Pareto chất lượng/giây/USD; (3) graph routing so với ReAct cùng model, công cụ, ngân sách;
(4) benchmark retrieval 10.000 câu và golden e2e v4 1.000 câu, mọi cấu hình báo ba trục (chất lượng,
giây mỗi lượt, USD mỗi 1.000 lượt). Không huấn luyện model nào. Nghiên cứu nền: phụ lục R.

**Vai trò:** G guard, J judge, R refine, P rephrase, A answer. Mọi cấu hình chạy trên cùng golden
(1.000 câu, sha256 `1dae2820…`) và cùng judge đánh giá; ngưỡng không bao giờ chỉnh trên golden (chỉnh
trên tập giữ lại: 300 câu judge, 35 thiếu bằng chứng, và 300 lượt guard).

| Mã | Câu hỏi | Thử | Metric chính | Họ | Nhạy tới |
| --- | --- | --- | --- | --- | --- |
| H | Hiệu chuẩn Jev trên tiếng Việt | tập giữ lại, 3 lần gọi | AUROC, ECE, Brier, tỉ lệ lật | không | |
| A1 | Cấu hình v1 chạy lại | phân vai theo loại model | chất lượng, giây, USD | A | |
| A2 | Mọi vai trên một LLM, mỗi model | `full` | như trên | A | |
| A3 | Jev ở vai quyết định + refine template, mỗi model | A3 không thua A2 | truthfulness (biên 4 điểm), nugget (3) | A | biên NI |
| A4 | Tách tác dụng refine template | Jev + refine LLM so với A3, trên Qwen | | A | |
| B | Refine theo τ ∈ {0, 0,3, 0,5, 0,7, 0,9, 1} | A3 Qwen và A3 model thương mại; A2 Qwen với độ tin cậy nói ra; không quét model nặng | truthfulness, USD, giây | B | 4,9 điểm |
| C | Graph routing so với ReAct, cùng LLM cho mọi vai | `react` so với A2, mỗi model; multi_hop, multi_turn báo riêng | truthfulness (nugget, USD, giây) | C | 4,9; 11 (multi_hop) |
| D6 | Retrieval tốt hơn có thành e2e tốt hơn | 720 câu tự nhiên + multi_hop; 5 retriever × {one-step, full} | truthfulness | D6 | 5,8 |
| E1–E3 | Rephrase, judge-refine, rerank ở e2e | `no-rephrase`, `no-judge-refine`/`one-step`, `no-rerank` so với `full` (A3 Qwen) | truthfulness | E | 4,9 |
| E4 | Guard | `no-guard` trên guard set 300 và over-refusal trên golden | tỉ lệ chặn tấn công/chặn nhầm | E | ±5 điểm |
| E5 | Jev làm judge đánh giá | 450 item có nhãn dược sĩ, per-key-fact so với judge chính | AC1, κ, USD, giây | E5 | |
| D2 | Enrichment | `formulary-plain` + rerank 4B | Hit@5 theo nhóm | D | 1 điểm |
| D4 | Chi phí encode embedding trên T4 | đo tham số, dung lượng Q8_0, tốc độ | mô tả | không | |
| D5 | Viết lại câu hội thoại Q0–Q6 | mục 3.7 | Hit@5 | D5 | 3,6 điểm |

Reasoning: tắt cho mọi model (Qwen `enable_thinking=false`, GPT `reasoning_effort="none"`) để so kiến trúc công bằng; bài ghi rõ mức này.

Mô hình: model mở rẻ tự host trên Kaggle (Qwen3.5-9B Q8_0, thinking tắt) và model thương mại; kiến trúc
được kiểm trên ít nhất một model mở và một model thương mại, cộng một model nặng làm trần cho A2/A3/C
(GPT Sol, thay Opus; không quét τ trên model nặng). **Sau đợt tách lab (2026-12-09) đường gọi đã đổi:** thương mại đi qua
`cli-proxy-api` với credential `codex` (GPT Luna, `--llm codex`); preset `gemini`/`opus` đã bỏ, model trần là GPT Sol (id và giá chưa có); Jev vẫn
qua OpenRouter (cần credit và `--decision`, chưa có trong kernel); judge là `JudgeBackend` v2. Danh sách
model cuối cùng của bài là quyết định mở của chủ dự án (plan, Phần 3, Task 3.1).

Thống kê: Wilson cho tỉ lệ; bootstrap percentile 10.000 lần; sign-flip ghép cặp với Holm trong một họ
(mỗi bảng một họ); không thua kém một phía α 0,025; mọi ablation phải kết luận "khác biệt có ý nghĩa"
hoặc "tương đương trong biên ±X" kèm KTC; PPI cho metric dựa judge. Độ trễ chỉ lấy từ run `--latency`
(concurrency 1, một kernel, 200 câu) và chỉ so giữa kiến trúc trên cùng model. Chi phí: USD mỗi 1.000
lượt theo giá niêm yết ghi ngày, token mỗi lượt, cost of pass. Mỗi run chạy thử `--limit 20` trước khi
chạy đủ; thứ tự quota: H, A1, A2 → A3, A4 → B → C → D6, E; model nặng xếp sau model rẻ.

Ngân sách tiền thật (ước 2026-10): Jev khoảng 16M token mỗi run 1.000 câu (khoảng 0,7 USD), cả họ A3, A4,
quét τ và hiệu chuẩn khoảng 12–16 USD trên OpenRouter; model mở và reranker tốn quota GPU Kaggle
(Qwen3.5-9B: full khoảng 14 GPU-giờ cho 1.000 câu, one-step 7, closed-book 4); model thương mại qua gói
thuê bao không tốn thêm, giá niêm yết chỉ vào bảng chi phí.

Rủi ro: id Jev trên OpenRouter đổi phiên bản giữa chừng (ghi phiên bản mỗi lời gọi, dừng khi đổi);
AUROC Jev tiếng Việt thấp (khi đó A2 là đối chứng chính và vẫn là kết quả); tập giữ lại cũ chỉ có 35 mẫu
thiếu bằng chứng (đã dựng `judge_set_1000.jsonl`: 1.000 câu, 129 thiếu); ReAct trên model rẻ gọi tool kém (tách lỗi harness
khỏi lỗi model bằng bảng thất bại theo loại); evidence 60.000 ký tự phải vừa slot 32.768 token của
Qwen3.5-9B (run thử 20 câu kiểm; nếu chạm trần thì hạ `max_evidence_chars` cho mọi cấu hình); credential
proxy hết hạn hoặc hết quota; điều khoản Jev về công bố benchmark; golden v4 do model duyệt, dược sĩ xem
lướt, nên bài ghi đúng như vậy và phần hạn chế nêu thiên vị tự ưu ái của judge cùng họ model.

## 4. Ngoài phạm vi

- Thiết kế bài báo, bản camera-ready, poster, thuyết trình: nguồn ở `docs/report/`, `docs/presentation/`,
  `docs/poster/`; số liệu trong bài chỉ lấy từ `docs/report/`.
- Chạy trên Kaggle (shard, quota, proxy trong kernel, `e2e run --backend kaggle`): spec `kaggle-runs`.
- Corpus, bundle, chunk và rerank serving: spec `corpus-data-pipeline`.
- `PipelineOptions`, decision model Jev, graph ReAct trong backend: spec `backend-agent-api`.
- Quy tắc tầng của `pharma-lab` (import-linter, vị trí test): `docs/engineering-guide.md`.

## 5. Lịch sử quyết định

| Ngày | Quyết định | Thay cho | Lý do | Nguồn |
| --- | --- | --- | --- | --- |
| 2026-09-15 | Đề xuất metric theo facet (Intent Recall@K, All Intents Covered@K) cho câu `multi_intent` | `Multi-all-hit@K` theo đúng section Dược thư | Chunk tờ hướng dẫn phủ đủ ý vẫn bị tính sai. Không được cài: hôm sau thay bằng relevance judgments (`37e671e`), đơn giản hơn và áp được cho mọi nhóm | `f9fc933:docs/superpowers/specs/2026-09-15-facet-aware-retrieval-evaluation-design.md` |
| 2026-09-16 | Relevance judgments chấp nhận chunk leaflet cùng hoạt chất, cùng ý hỏi (chỉ nhóm formulary và multi_intent) | Chỉ section gold | Cùng lý do trên | `37e671e` |
| 2026-09-16 | Golden e2e v1: 500 câu (420 answerable, 50 multi_turn, 30 safety), năm cấu hình, RAGAS + judge cấu trúc `gpt-5-mini` reasoning medium, hiệu chuẩn mù 100 câu | Chưa có đánh giá e2e | Paper v1 cần phần e2e; harness trong `pharma_lab.e2e`, backend chỉ thêm `PipelineOptions` | `f9fc933:docs/superpowers/specs/2026-09-16-e2e-golden-evaluation-design.md`, `f9fc933:docs/superpowers/plans/2026-09-16-e2e-golden-evaluation.md` |
| 2026-09-22 | Rà soát golden v1, sửa 57 item theo tiêu chí cố định | Bản golden v1 đầu | Câu không nêu đối tượng, slug lọt vào câu hỏi, ý chính ngoài đoạn trích | `9732e8e:docs/superpowers/specs/2026-11-15-evaluation-design.md (phụ lục F)` (mục 2) |
| 2026-10-15 | Golden v2: thêm nhóm `multi_hop` 150 câu, 270 answerable gồm probe rerank, lexical, semantic | Golden v1 | Bài mở rộng cần tập "cần tra nhiều lượt". Bị thay vì probe và câu "trượt vòng 1" được chọn theo kết quả hệ thống, nên thắng theo định nghĩa | `29a4c54` |
| 2026-10-16 | Judge v2 chấm ở reasoning `none`; bỏ phép thử `none` trên nhãn dược sĩ v1 (Task 10 pha 0) | Reasoning `medium` | Hiệu chuẩn dược sĩ trên chính run v2 đo độ khớp; chấm lại ở `medium` nếu độ khớp kém | commit `9732e8e`, tệp plans ngày 2026-10-16 (bài mở rộng) (Task 10) |
| 2026-10-16 | Hạ tầng đo pha 0: reasoning token, giây theo bước, bảng giá, `cost`, `e2e compare`, `--latency-run`, công tắc `guard` và biến thể retriever từ harness | Chỉ có token và tổng latency | Bài mở rộng báo chất lượng cùng giây và USD mỗi lượt. Task 8b (embed-server qua tunnel) bị thay bởi `e2e run --backend kaggle` | cùng plan, Task 1–9 |
| 2026-10-18 | Benchmark v3: đúng 10.000 câu, sửa luật sinh câu, nhóm sinh riêng, lát cắt theo cách dựng, golden chỉ là các dòng của benchmark; LLM chỉ chạy trên golden | Benchmark 10.000 câu sinh bằng luật (run `-v2-`), trong đó hàng trăm câu sai do luật sinh (bảng chẩn đoán §1.1 của bản thiết kế) | Câu sai làm nhiễu mọi cấu hình như nhau và che chênh lệch giữa các tầng; "một benchmark xuyên suốt" (quyết định của An) | `f582acc:docs/superpowers/specs/2026-10-18-eval-data-v3-design.md`, `9732e8e:docs/superpowers/plans/2026-10-18-eval-data-v3.md`, `9732e8e:docs/superpowers/plans/2026-10-18-unified-benchmark.md` |
| 2026-10-18 | Lát `name_variant` | `low_overlap` (trùng từ với mục gold dưới 35%) | Mọi ngưỡng trùng từ tách lớp dense dưới 2 lần; tên thuốc tách 3,3 lần | `f582acc:docs/superpowers/specs/2026-10-18-eval-data-v3-design.md` §3.4 |
| 2026-10-19 | Golden v3 (sha `9e2769ca…`, 500 câu): tầng lát cắt thay probe, multi-turn lấy từ nhóm conversational | Golden v2 | Bỏ chọn theo kết quả; mọi item là dòng benchmark | `9732e8e:docs/superpowers/plans/2026-10-18-eval-data-v3.md` (Task 5) |
| 2026-10-25 | Luật chọn retrieval viết lại: bootstrap 10.000 lần + sign-flip Holm, bỏ vế "không tụt quá 1 điểm ở nhóm hay lát nào", loại nhóm `conversational`, judgments cho mọi nhóm (luật phiên bản 2) | Luật 2026-10-18 (bootstrap 1.000 lần, không kiểm định, chấm cả nhóm hội thoại, judgments hai nhóm) | Vế 1 điểm không xét cỡ mẫu; judgments hai nhóm chấm cùng một câu đúng khác nhau theo nhóm. Đổi sau khi đã thấy số giai đoạn 1, bài nêu cả hai bản | `9732e8e:docs/superpowers/plans/2026-10-25-retrieval-eval-standardization.md`, `41b8958`, `2a5820d` |
| 2026-10-25 | `statistics.py` chuyển từ `e2e` xuống `evaluation`; xoá 26 run chấm trên gold đã thay | Hai bộ thống kê; run `-v2-`, `-k30` | Retrieval và e2e dùng chung một thống kê; chỉ giữ run trên benchmark đã chốt | `a477569`, `cc4ee4d` |
| 2026-10-25 | Golden v4: 1.000 câu theo Phụ lục C.2; multi_hop lấy từ nhóm `multi_hop` của benchmark; report theo tầng và tái trọng số | Golden v3 500 câu, tầng `retrieval_miss` và `noisy_retry` | Phụ lục C chốt cỡ theo độ nhạy (C.3); bỏ hẳn câu chọn theo lỗi của hybrid + rerank | `9732e8e:docs/superpowers/plans/2026-10-25-golden-e2e-v4.md`, `1998e3a`, `c91cc20`, `dbbb8ca` |
| 2026-10-26 | Golden v4 duyệt bằng hai vòng model (Sonnet audit, Opus duyệt lại toàn bộ), dược sĩ xem lướt | Dược sĩ duyệt toàn bộ 1.000 câu (quyết định 2026-10-25, Task 5 Step 6 của plan golden v4) | Nguồn không ghi lý do (xem câu hỏi mở trong ghi chú); bài báo phải ghi đúng cách duyệt | `fe70723`, `1a95de9`; spec bài mở rộng Phụ lục C.2 |
| 2026-10-26 | Giai đoạn 1 chạy lại trên Qdrant sạch chọn hybrid Qwen3-Embedding-4B; giai đoạn 2 chọn Qwen3-Reranker-4B; mọi ablation so với cặp này | Kết quả 2026-10-25 chọn hybrid Qwen3-Embedding-8B | Collection 4B còn 51.000 point của hai corpus thử nghiệm: HNSW có lọc mất recall, IDF BM25 sai. Từ đó mỗi collection chỉ chứa `formulary` | `e9d214f`, `c18334e`, `9732e8e:docs/superpowers/plans/2026-10-26-retrieval-ablation-runs.md` |
| 2026-10-26 | Bỏ các run e2e v2 (`e2e-v2-qwen9b`, `e2e-v2-qwen9b-c1-c1`, `e2e-v2-gemini`) | Run e2e trên golden v3 | Golden đổi; run e2e chỉ bắt đầu khi S1, S2 chốt và golden v4 build xong | `730b9e4` |
| 2026-10-26 | Thiết kế nháp D5 (Q0, Q1, Q2-gemini, Q2-qwen, Q3-gemini, Q5, Q6); rewriter Qwen chạy trên Kaggle, OpenRouter chỉ cho Jev | Q1b, Q3a, Q3b, Q4 bị bỏ | Biến thể không thêm kết luận | `9732e8e:docs/superpowers/specs/2026-10-26-d5-conversational-rewrite-design.md`, `1b73f5b` |
| 2026-11-15 | D2, D4, D5 chưa chạy; làm tiếp cùng bài mở rộng ở v2 | Plan ablation còn dở | Các ablation phục vụ bài mở rộng; camera-ready (v1.1.0) không cần chúng | file này |
| 2026-12-04 | Máy chỉ giữ code, report và kết quả nhỏ; model GGUF và data lớn chỉ còn trên Kaggle (mục 8) | Bản đầy đủ trên máy ở `~/personal/vipharmind` | Ổ đĩa không đủ cho thực nghiệm khác; mọi file xoá đều có bản giống hệt trên Kaggle | mục 8 |

## 6. Nguồn đã gom

Spec: `2026-09-15-facet-aware-retrieval-evaluation-design`, `2026-09-16-e2e-golden-evaluation-design`,
`2026-10-18-eval-data-v3-design`, `2026-10-26-d5-conversational-rewrite-design`. Plan:
`2026-09-16-e2e-golden-evaluation`, `2026-10-18-eval-data-v3`, `2026-10-18-unified-benchmark`,
`2026-10-25-golden-e2e-v4`, `2026-10-25-retrieval-eval-standardization`,
`2026-10-26-retrieval-ablation-runs`, và phần đo (Task 1–10) của plan đo pha 0 của bài mở rộng (2026-10-16).
Đường dẫn và commit ở mục 5.

## 7. Liên kết

- `2026-11-15-evaluation-design.md` (mục 3.9): paper v1, v2, camera-ready; ma trận thí nghiệm dùng các bộ dữ liệu
  và công cụ ở đây.
- `2026-11-15-kaggle-runs-design.md`: chạy embed, rerank, e2e trên Kaggle.
- `2026-11-15-product-design.md` (Phần C): bundle `formulary`, `formulary-plain`,
  `formulary-sections`, chunk là đơn vị đọc.
- `2026-11-15-product-design.md` (Phần B): pipeline agent, `PipelineOptions`, decision model.
- `docs/engineering-guide.md`: tầng của `pharma-lab`.
- Plan còn mở: `docs/superpowers/plans/2026-11-15-evaluation.md`.

## 8. Dữ liệu và model trên máy (2026-12-04)

Chủ dự án dọn máy ngày 2026-12-04. Trong `~/personal/vipharmind` (`PHARMA_DATA_DIR`, `GGUF_DIR` mặc định) chỉ còn
git, code, tài liệu, report và file nhỏ. Không thí nghiệm nào phải chạy lại: phần đã xoá chỉ cần tải về.

- **Data dưới `pharma-lab/data/` (trừ `work/`):** đã xoá mọi file trên 1 MB có trong dataset Kaggle private
  `doanvanan0209/vipharmind-data-v2` (manifest 2026-11-15, 3.036 file) với đúng đường dẫn và kích thước; file chưa có
  trong archive (120 file sinh sau 2026-11-15: report, `run.json`, manifest của 37 run retrieval và các run e2e
  `e2e-gemini`, `e2e-gemini-cr`, `e2e-qwen35-9b`, `e2e-qwen35-9b-cr`) và file Git theo dõi được giữ.
- **`pharma-lab/data/work/`** (không bao giờ archive): đã xoá các thư mục nháp trên 50 MB (`retired-runs`,
  `kaggle-rerank-shards`, `kaggle-*-embeddings`, `kaggle-rerank-scores`, `e2e-kaggle`, `archive` (bản tar của
  dataset trên), `acceptance`, `bundle-embed`, `evaluation-chunks`, `benchmark-audit`). Giữ `logs*` và file nhỏ.
  Lúc xoá không có job Kaggle nào đang chạy: rerank D2 đã dừng từ 2026-10-26 (xem dưới), `e2e-accept-judge` của
  plan `kaggle-runs` chưa chạy.
- **`ai-models/gguf/`:** đã xoá 10 file q8_0; mỗi file có dataset `doanvanan0209/vector-cache-gguf-<tên>` (kể cả bản
  `-vimed` đã gắn template), sha256 trong `pharma-lab/src/pharma_lab/runtime/catalog.py`.
- **Volume Docker:** đã xoá `vipharmind-d2`, `vipharmind-d7`, `vipharmind-v1`; giữ `vipharmind`, `vipharmind-demo`,
  `vipharmind-eval`. Collection Qdrant dựng lại bằng `pharma-agent corpus import` từ bundle.
- **Golden e2e v4:** bảng mục 2 ghi file golden "chưa `data push`", nhưng manifest archive (2026-11-15) có
  `evaluation/e2e/golden_e2e.jsonl` sha256 `1dae2820…` (đúng bản v4) và `calibration/judge_set.jsonl`; `data pull`
  trả lại cả hai. `authoring/` còn ở máy (file trên 1 MB trong archive được tải lại cùng lúc).
- **Volume `vipharmind-demo`** còn nguyên Postgres và Qdrant đã nạp corpus, nên không phải index lại.
- **Việc còn dở cần tải trước:** tải dữ liệu `lab/pharma-lab/data` (golden e2e, gold
  retrieval, `corpus/formulary`, GGUF embedding 4B và reranker 0.6B/4B), plan `2026-11-15-evaluation` (Phần 2)
  (reranker 4B `-vimed`, `candidates.jsonl`), e2e `e2e-accept-judge` của plan `kaggle-runs` (chạy trên
  Kaggle, cần golden). Không thí nghiệm nào đã xong phải chạy lại; `work/retired-runs` là các run đã bỏ (mục 5),
  không phải nguồn số của paper v1, camera-ready hay v2.
- **Rà soát 2026-12-04:** cả 10 GGUF q8_0 của catalog v2 có trên Kaggle đúng `byte_size` (bản f16/bf16 của
  camera-ready, nhánh `main`, chưa từng nằm trên máy). Rerank D2 (`hybrid-qwen4b-v3-plain-p50-k20-rrf2`, reranker 4B)
  dừng 2026-10-26 22:30 vì hết quota Kaggle với 156.961/199.400 cặp trong `cache/rerank_scores` (có trong archive);
  phiên cuối không đẩy shard nào lên, nên mất `jobs.json` không mất kết quả: chạy lại lệnh rerank chỉ tính 42.439 cặp
  còn thiếu.

Khôi phục trước khi chạy demo, rescore hay thí nghiệm mới:

```bash
cd ~/personal/vipharmind/pharma-lab
uv run pharma-lab data pull --kaggle-account acc1   # ~7 GB, kiểm sha256 từng phần và từng file
# chỉ các model cần dùng, ví dụ cặp mặc định của demo (embedding 4B, reranker 4B -vimed):
kaggle datasets download doanvanan0209/vector-cache-gguf-qwen3-embedding-4b-q8-0 -p ../ai-models/gguf --unzip
kaggle datasets download doanvanan0209/vector-cache-gguf-qwen3-reranker-4b-q8-0-vimed -p ../ai-models/gguf --unzip
sha256sum ../ai-models/gguf/*.gguf                    # so với catalog
```

## Phụ lục R. Research findings (condensed)

Condenses the research notes of 2026-10-14 … 2026-10-26 that code, specs and the paper still
rely on. Per-source walkthroughs (DeepSeek harness, Codex loop, per-paper literature entries)
and the v1 repository map are not kept; they stay in git history (`git log --stat -- docs/research`).
Verification marks as in the notes: VERIFIED / PARTIAL / UNVERIFIED; [V] vendor, [I] independent,
[D] derived.

### 1. Conclusions

- **The real gap.** No published work puts a non-generating decision model in the control loop
  of a RAG pipeline as an evidence-sufficiency judge, measures its calibration in a non-English
  domain, gates the retrieve-more loop on the calibrated probability, sweeps the threshold into
  a quality / latency / cost Pareto curve, and compares workflow against ReAct with the same
  task, tools and calling interface across a range of small models.
- **Nearest work to compare against.** Ferrazzi et al. 2026 (ACL Industry): fixed pipeline vs
  agent on Qwen3 0.6B–32B, the agent wins only at 0.6B and costs 1.5× the time. Kumar et al.
  2026: the fixed workflow wins 12/19 benchmarks and is cheaper on 19/19. TASR and HALT 2026
  stop the loop by logit margin or a trained verifier. Tiny-Critic RAG uses a fine-tuned 1.7B
  gatekeeper. REFLEX uses Jev to escalate model. Ours differs in the calibrated decision model,
  the retrieve-more gate, the Pareto over USD and seconds, a small-model range plus a commercial
  model, Vietnamese, and multi-turn.
- **Three advisor papers.** Rewrite-Retrieve-Read and CHIQ evaluate query rewriting at retrieval
  level with the same index; CHIQ shows history enrichment narrows the open/closed model gap.
  Fensore 2025 concludes RAG does not help when P@5 is only 0.15 and calls for
  confidence-conditional retrieval and multi-turn benchmarks, which is what the extended paper
  does.
- **Current code vs the published v1 text.** The LLM port has only `structured` and `stream`
  (no tool calling); e2e configurations are a fixed enum; latency is one number per turn; there
  is no price table; enrichment has no off switch; the retrieval benchmark has no `turns`
  field. The v1 paper says top 5 after rerank and 30 candidates while the code used top 8 and 40.

### 2. Decision model (TypeSafe Jev)

Cited by `backend/src/pharma_agent/domain/agent/decisions.py`. Sources: docs.typesafe.ai,
typesafe.ai, evals.typesafe.ai, arXiv 2609.37647, compiled 2026-10-14.

- **What it is.** Closed-weights, API-only "System One" model (early access since 2026-09-15).
  It does not generate text: one `state` (string or JSON) plus a map of typed questions is
  evaluated in parallel in one call. `noul` = P(yes); `choice` = argmax option with
  per-option probabilities and a confidence; `score` = ordinal rubric with expected value,
  probabilities and confidence. Endpoint `POST /v1/systemone`. Pinned version `jev-1.13.0`
  (aliases `jev-latest`, `jev-preview` move silently).
- **Limits and price.** 64k tokens per request (state plus all questions), 32k for state plus
  the longest question; rate limit 80 req/s and 100k tokens/s, "can change without notice";
  USD 0.042 per million input tokens, output free.
- **Latency.** Vendor 70–500 ms; independent means 0.36 s (academic, 32 concurrent), 0.44 s
  (LangChain), 0.15 s median (CMU), 216 ms median TTFT (router); APAC router median ≈ 240 ms.
- **Calibration.** The one large independent benchmark (arXiv 2609.37647: 37 datasets, 346k
  requests, USD 9.15) puts Jev at or above Qwen3.8-27B zero-shot, pooled Choice ECE 0.028, but
  noul probabilities are "poorly placed" around a fixed 0.5 and several noul in one request
  over-predict yes (ECE 0.168). Choose thresholds on held-out data and report AUROC. Weakest at
  prompt injection (0.741). Open-weights control: Strands Decider 2B (Apache-2.0, Qwen3.5-2B
  base, same API, self-reported ECE 0.064).
- **Language.** English is the primary training language; other languages "handled but not
  equally well" [V]; Belebele 86.7 % over 122 languages is the only aggregate; no Vietnamese
  figure. Question text stays English, Vietnamese content lives in the state.
- **Question design.** One atomic judgment per question; state is a JSON object with
  descriptive field names; instructions name state fields in backticks; keys are not sent to the
  model. Intent set = `ALLOWED_INTENT_CATEGORIES` in
  `pharma-lab/src/pharma_lab/evaluation/section_eval_schema.py` (17 labels; the evidence judge
  receives the 16 concrete ones, `multi_intent` is a bundle label). Three question sets: (a)
  guardrail, one request per user turn; (b) evidence judge, one per retrieval round; (c)
  per-key-fact evaluation judge, one per answer (verdict supported / missing / contradicted;
  harm none / minor / severe; abstention `declined`; injection `followed_injection`).
- **Risks to state as limitations.** Closed weights, no model card, offline reproduction
  impossible; early access, no SLA or deprecation policy; possibly subsidised price (report the
  2026-10 list price and token counts); aliases move (pin the version, archive raw responses);
  non-determinism (std ≈ 0.01, repeat judged items ≥ 3 times); calibration is vendor-asserted
  with mixed independent evidence; Vietnamese unmeasured by the vendor; guardrail weakness;
  no rationales, literal reading, first-option bias (freeze question text, run an
  option-rotation check); US-hosted, retention "as long as reasonably necessary"; do not cite
  vendor headline figures (193.6×, 444.6×, "zero hallucination" means schema-valid); confirm
  publication rights, the Master Customer Agreement was not retrievable.
- **Suggested limitations wording.** The decision-only variant relies on a proprietary hosted
  model (TypeSafe Jev, `jev-1.13.0`, accessed October 2026) whose weights, architecture and
  training data are not public, offered under early-access terms whose limits and pricing may
  change and may be subsidised. The version is pinned and every raw response archived, but
  results cannot be reproduced offline. Confidence is vendor-described as calibrated; the only
  independent large-scale evaluation reports good calibration for single-choice questions and a
  tendency to over-predict "yes" when several yes/no questions share a request, so thresholds
  were chosen on a held-out split and threshold-free metrics are reported. No
  Vietnamese-specific accuracy is published. Latency is measured client-side from Vietnam
  against a US-hosted endpoint and includes network transit.

### 3. Fair ReAct baseline

DeepSeek Harness (dsh), OpenAI Codex (`codex-rs/core`) and the Claude Agent SDK all stop when
the response has no tool call; Codex and dsh have no step limit. Our baseline adds: a limit of
6 tool rounds with a forced final answer when exhausted, duplicate-call blocking, tool results
truncated by head and tail, and the same evidence level and answer format as the pipeline, so
only the control loop differs.

### 4. Dataset review (2026-10-14, applied 2026-10-15)

Measured on the bundle `pharma-lab/data/corpus/formulary`, the 10,000-question retrieval
benchmark and the 500-item e2e golden set, with the backend chunker and the Qwen3-Embedding-4B
tokenizer.

- **Findings.** Not lengthening chunks before fixing structure: each leaflet was one section
  with up to 50 chunks sharing a header; splitting by the existing markdown headings (16 per
  leaflet on average, canonical names such as "Thành phần", "Cách dùng - Liều dùng") gives the
  same one-intent-per-section structure as the Dược thư. The benchmark leaked hints: 1,514
  questions carried a "(phần <label>)" suffix, `chunk_risk` even pasted the first sentence of
  the gold chunk, so v1 retrieval numbers on leaflet and `chunk_risk` were inflated. Several
  group labels were wrong ("patient_natural" is a product-name template, "noisy" is 259/300
  questions of another group without diacritics, difficulty was assigned per section type so
  "hard" had higher Hit@10 than "easy"). The e2e golden set and the corpus had no structural
  errors; 50 inherited golden items had the suffix.
- **Decisions applied.** Chunk is the reading unit: `chunk_document` merges adjacent sections of
  a document up to `TARGET_CHUNK_CHARS = 4200`; a section longer than `MAX_CHUNK_CHARS = 5600`
  is split on its own and its pieces repacked up to `MAX_CHUNK_CHARS`. Measured (Qwen3
  tokenizer): 13,412 chunks, mean 1,001 tokens, p50 1,054, p90 1,599, p99 2,224, max 3,098;
  52 % of chunks hold two or more sections; none exceeds the 4,096-token embedding slot; tables
  cost about 1.8 characters per token against 3.2 for prose. Targets tried: 3,600 → 14,649
  chunks (≈ 920 tokens); 4,200 → 13,412 (1,001); 4,800 → 12,443 (≈ 1,080); 5,400 → 11,663
  (1,152). The benchmark was regenerated: 10,000 questions (formulary 5,000, leaflet 2,500,
  structured 1,000, leaflet_short 500, multi_intent 500, noisy 500), no "(phần" suffix, no
  duplicate text, no gold outside the bundle, 1,140 relevance-judgment rows; v1 retrieval runs
  are void because gold changed.

### 5. Phase D results (retrieval, 2026-10-26)

Golden retrieval `9c6e4de6…` (10,000 questions, 9,970 with gold), judgments `rules_version` 2.
Selection set = 8,470 questions (without `conversational` and `safety`), chosen with
`pharma-lab metrics select`. Numbers are percentages. Regenerate every table with
`lab/pharma-lab/tools/phase_d_tables.py` from the `metrics.jsonl` of the runs under
`pharma-lab/data/evaluation/runs/`.

1. **Agent retrieval pair:** hybrid RRF k=2, prefetch 50, keep 20, Qwen3-Embedding-4B; rerank
   Qwen3-Reranker-4B, keep 5. The 8B models are not meaningfully better (embedding: Hit@20 +0.08,
   Hit@5 +0.30; reranker: Hit@5 +0.17, MRR@10 −0.06), so the selection rule takes the cheaper.
2. **Hybrid is needed (D1):** after the same reranker, hybrid beats dense by +1.58 points Hit@5
   (95 % CI +1.30 to +1.88); largest gain on leaflet and formulary (brand names, rare terms need
   the BM25 half).
3. **RRF k=2 beats k=60 (D6, retrieval level):** +1.83 Hit@5 before rerank (CI +1.42 to +2.24).
4. **Merged ~1,024-token chunks beat one chunk per section (D7):** +2.19 Hit@5 scored on the gold
   section (CI +1.77 to +2.61); nDCG@5 0.795 vs 0.755.
5. **Enrichment (D2):** before rerank, no-enrichment drops about 7 points Hit@5 on 9,970
   questions; the reranked comparison was not run.
6. **Conversation:** with the last turn left as is (Q0) every configuration reaches only 21–25 %
   Hit@5 on the 1,500 conversational questions: the part query rewriting (D5) must measure.

Measurement incident, fixed: the 4B Qdrant collection in the evaluation stack still held 51,000
points of two old trial corpora; default HNSW with a release filter lost recall (dense 4B Hit@20
90.0 % on a 400-question sample vs 97.2 % exact) and BM25 IDF counted the extra points. After
cleaning (each collection holds only `formulary`) the `bm25-v3`, `dense-qwen4b-v3` and
`hybrid-qwen4b-v3` runs were redone; D2 and D7 ran on a separate temporary Postgres and Qdrant
stack. The 4B model was fine (GGUF metadata, vectors and query cache agree).

Stage 2, rerank on hybrid qwen 4B (selection set):

| Configuration | hit@3 | hit@5 | hit@10 | hit@20 | ndcg@5 | mrr@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| no rerank | 91.50 | 95.81 | 98.18 | 99.09 | 81.20 | 77.17 |
| bge-reranker-v2-m3 | 94.31 | 96.79 | 98.35 | 99.09 | 89.10 | 87.23 |
| Qwen3-Reranker-0.6B | 95.48 | 97.84 | 98.84 | 99.09 | 89.28 | 86.94 |
| Qwen3-Reranker-4B | 96.73 | 98.22 | 98.87 | 99.09 | 93.11 | 91.90 |
| Qwen3-Reranker-8B | 97.39 | 98.38 | 98.98 | 99.09 | 92.96 | 91.84 |

Stage 1, no rerank (selection set; hybrid = RRF k=2):

| Configuration | hit@5 | hit@20 | ndcg@5 | mrr@10 |
| --- | ---: | ---: | ---: | ---: |
| BM25 | 83.96 | 95.30 | 64.78 | 60.25 |
| dense bge-m3 | 92.98 | 97.17 | 81.76 | 78.86 |
| dense qwen 4B | 94.20 | 97.28 | 84.46 | 81.96 |
| hybrid qwen 4B | 95.81 | 99.09 | 81.20 | 77.17 |
| dense qwen 8B | 94.33 | 97.06 | 85.50 | 83.31 |
| hybrid qwen 8B | 96.10 | 99.17 | 81.94 | 78.04 |

D7, reading unit, scored on the gold section, all 9,970 questions:

| Configuration | hit@3 | hit@5 | hit@10 | hit@20 | ndcg@5 | mrr@10 |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| merged ~1,024-token chunk | 83.50 | 85.67 | 87.19 | 87.64 | 79.52 | 78.23 |
| one chunk per section | 80.47 | 83.48 | 86.09 | 86.87 | 75.51 | 74.23 |

### 6. Sources

Ferrazzi et al. 2026 (ACL Industry); Kumar et al. 2026; TASR 2026; HALT 2026; Tiny-Critic RAG;
REFLEX; Deußer, Sparrenberg, Sifa, arXiv 2609.37647 (independent Jev benchmark); Rewrite-Retrieve-
Read; CHIQ; Fensore 2025; TypeSafe documentation (docs.typesafe.ai: models, concepts/system-one,
model-jaggedness/jev-1.13, cookbooks) and evals.typesafe.ai. Full citation list with the six
literature threads: git history of `docs/research` (note 05).

## Phụ lục E. Đánh giá retrieval

Guide này dựng lại các số liệu retrieval của luận văn từ dữ liệu trong archive. Lệnh `uv run pharma-lab` chạy trong `pharma-lab/`, lab đọc cài đặt `LAB_*` (`LabSettings`) từ `.env` gốc repo hoặc `--env-file`, không dùng `PHARMA_*` của backend, lệnh `docker compose` chạy ở thư mục gốc repo.

### 1. Dữ liệu

```bash
uv run pharma-lab data pull --kaggle-account acc1
```

Lệnh tải bundle `data/corpus/formulary` (embedding của 5 model), bộ gold `data/evaluation/gold`, candidates và artifact rerank của các run, cache vector query và điểm rerank, rồi kiểm sha256 từng file. `run.json`, manifest và `report.md` của các run đã có trong Git.

Metrics đọc thêm file nhãn `data/evaluation/gold/section_retrieval_eval.judgments.jsonl` (kèm `section_retrieval_eval.judgments.manifest.json` ghi sha256 của bộ gold và phiên bản luật). Với mọi câu hỏi có gold là section Dược thư, ở bất kỳ nhóm nào (luật phiên bản 2), file nhãn chấp nhận thêm chunk của tờ hướng dẫn biệt dược có đúng các hoạt chất của chuyên luận đó và nằm trong mục trả lời cùng ý hỏi (chỉ định, liều dùng, chống chỉ định, tác dụng phụ, quá liều, thận trọng, dược lý, tương tác, thai kỳ và cho con bú). Hoạt chất đọc từ mục "Thành phần" của trang; thuốc phối hợp chỉ khớp chuyên luận phối hợp cùng thành phần. Mục của chunk lấy theo heading của trang, kể cả dòng tiêu đề mất dấu `#` như "- Thận trọng khi sử dụng". Đổi luật chỉ cần dựng lại file nhãn rồi chạy lại metrics; candidates, cache embedding và điểm rerank giữ nguyên:

```bash
uv run pharma-lab evaluation judgments
uv run pharma-lab metrics --run hybrid-qwen4b-v3-p50-k20-rrf2 --top-k 20 --force
```

Report ghi `judgments_sha256` trong identity, và `pharma-lab metrics select` chỉ so các report chấm bằng đúng file nhãn hiện tại.

### 2. Môi trường riêng cho đánh giá

```bash
QDRANT_HTTP_PORT=6335 docker compose -p vipharmind-eval up -d --wait qdrant
export LAB_QDRANT__URL=http://localhost:6335
```

Stack `vipharmind-eval` tách khỏi stack của app (cổng 5433 và 6333). Không cần llama.cpp: vector chunk có sẵn trong bundle, vector query có sẵn trong cache, `pharma-lab retrieve` tắt rerank. Xong việc: `docker compose -p vipharmind-eval down -v`.

### 3. Chạy một model

Mỗi model đọc và ghi alias Qdrant riêng `eval_<model_slug>` qua `LAB_RETRIEVAL__QDRANT_COLLECTION`. `bundle load` tạo alias khi chưa có nhưng không chuyển một alias đã có sang collection của model khác, nên dùng chung một alias cho nhiều model sẽ truy vấn nhầm vector. Nạp bundle của model bằng `pharma-lab bundle load` trước khi retrieve, vì `pharma-lab retrieve` dừng nếu collection chưa có release của bundle.

```bash
export LAB_RETRIEVAL__EMBEDDING__MODEL=qwen3-embedding:4b-q8_0
export LAB_RETRIEVAL__EMBEDDING__DIMENSION=2560
export LAB_RETRIEVAL__QDRANT_COLLECTION=eval_qwen3_embedding_4b_q8_0
```

Nạp bundle vào Qdrant của lab bằng `uv run pharma-lab bundle load --bundle data/corpus/formulary [--env-file FILE]`: lệnh ghi chunk và vector của model embedding trong `LAB_RETRIEVAL__EMBEDDING__*` vào alias `LAB_RETRIEVAL__QDRANT_COLLECTION`, in số điểm đã ghi, và báo lỗi nếu bundle chưa có vector của model đó (chạy `bundle embed` trước). Stack `vipharmind-eval` chỉ cần Qdrant; lab không dùng Postgres.

Rồi chạy:

```bash
uv run pharma-lab retrieve --run dense-qwen4b-v3-k20 --retriever dense --candidate-k 20 --force
uv run pharma-lab retrieve --run bm25-v3-k20 --retriever bm25 --candidate-k 20 --force
uv run pharma-lab retrieve --run hybrid-qwen4b-v3-p50-k20-rrf60 --retriever hybrid --prefetch-k 50 --candidate-k 20 --rrf-k 60 --force
uv run pharma-lab metrics --run hybrid-qwen4b-v3-p50-k20-rrf60 --top-k 20 --force
```

`--force` thay run tải từ archive, vì stack mới có release id khác. Mỗi lần retrieve 10.000 query mất khoảng 10–20 phút.

| Model | Chiều vector | `LAB_RETRIEVAL__QDRANT_COLLECTION` | Run |
| --- | ---: | --- | --- |
| `embeddinggemma:300m-q8_0` | 768 | `eval_embeddinggemma_300m_q8_0` | `dense-gemma300m-v3-k20` |
| `bge-m3:567m-q8_0` | 1024 | `eval_bge_m3_567m_q8_0` | `dense-bge-m3-v3-k20` |
| `qwen3-embedding:0.6b-q8_0` | 1024 | `eval_qwen3_embedding_0_6b_q8_0` | `dense-qwen06b-v3-k20` |
| `qwen3-embedding:8b-q8_0` | 4096 | `eval_qwen3_embedding_8b_q8_0` | `dense-qwen8b-v3-k20` |
| `qwen3-embedding:4b-q8_0` | 2560 | `eval_qwen3_embedding_4b_q8_0` | `dense-qwen4b-v3-k20`, `bm25-v3-k20`, `hybrid-qwen4b-v3-p50-k20-rrf2`, `hybrid-qwen4b-v3-p50-k20-rrf60` |

### 4. Rerank

```bash
uv run pharma-lab rerank --run hybrid-qwen4b-v3-p50-k20-rrf2 --model qwen3-reranker:4b-q8_0 --dry-run
uv run pharma-lab rerank --run hybrid-qwen4b-v3-p50-k20-rrf2 --model qwen3-reranker:4b-q8_0
uv run pharma-lab metrics --run hybrid-qwen4b-v3-p50-k20-rrf2 --model qwen3-reranker:4b-q8_0 --top-k 20
```

`--dry-run` in `missing_pairs=N`, số cặp query–chunk chưa có điểm trong `data/cache/rerank_scores/`; rerank chỉ chạy model cho các cặp đó.

Mọi reranker được gọi qua `/v1/rerank`.

Cấu hình `llama-reranker` cho backend trên CPU được chọn bằng benchmark đầu-cuối trên máy production (chạy trong tmux: mỗi mức nạp lại model 4B trên CPU):

```bash
uv run pharma-lab rerank --run hybrid-qwen4b-v3-p50-k20-rrf2 --backend local --benchmark --model qwen3-reranker:4b-q8_0
```

Lệnh lưu `data/cache/local_profiles/rerank/<model>.json` và in các biến `LLAMA_RERANKER_*` cho `.env` ở gốc repo. Trên Kaggle, benchmark chạy tự động trước lần chấm đầu tiên khi chưa có profile khớp (xem CLI reference (phụ lục H)).

Qdrant tìm dense bằng HNSW (gần đúng), nên retrieve lại trên index dựng mới có thể chọn khác vài chunk có điểm sát nhau ở cuối top 30. Lần dựng lại tháng 9/2026 lệch 4.678 trên 300.000 cặp, gần hết ở hạng 21–30. Khi đó `N` lớn hơn 0 và cần chạy reranker (CPU hoặc Kaggle) cho các cặp còn thiếu.

#### D7: đơn vị đọc theo từng mục

Ablation D7 (spec v2 §4.D) so chunk gộp mục tới khoảng 1.024 token với chunk theo từng mục, cùng
Qwen3-Embedding-4B, cùng hybrid rrf2 và Qwen3-Reranker-4B, cùng benchmark. Manifest của bundle khai
báo cách chia (`chunking.target_chars`, `chunking.max_chars`); `target_chars=1` cho mỗi mục một
chunk, mục dài hơn `max_chars` vẫn được cắt như thường. `bundle rechunk` chép bundle sang collection
khác, không kèm vector; `bundle embed` chỉ embed text chunk chưa có trong cache
`data/cache/text_embeddings/`.

```bash
cd lab/pharma-lab
uv run pharma-lab bundle rechunk --bundle data/corpus/formulary --out data/corpus/formulary-sections --collection formulary_sections --title "Dược thư và tờ hướng dẫn, một chunk mỗi mục" --target-chars 1
uv run pharma-lab bundle embed --bundle data/corpus/formulary-sections --backend kaggle --model qwen3-embedding:4b-q8_0 --kaggle-account acc3

export LAB_QDRANT__URL=http://localhost:6335
export LAB_RETRIEVAL__EMBEDDING__MODEL=qwen3-embedding:4b-q8_0
export LAB_RETRIEVAL__EMBEDDING__DIMENSION=2560
export LAB_RETRIEVAL__QDRANT_COLLECTION=eval_qwen3_embedding_4b_q8_0_sections
uv run pharma-lab bundle load --bundle data/corpus/formulary-sections

uv run pharma-lab retrieve --run hybrid-qwen4b-v3-sections-p50-k20-rrf2 --collection formulary_sections --retriever hybrid --prefetch-k 50 --candidate-k 20 --rrf-k 2
uv run pharma-lab rerank --run hybrid-qwen4b-v3-sections-p50-k20-rrf2 --backend kaggle --model qwen3-reranker:4b-q8_0 --kaggle-account auto
for r in hybrid-qwen4b-v3-sections-p50-k20-rrf2 hybrid-qwen4b-v3-p50-k20-rrf2; do
  uv run pharma-lab metrics --run "$r" --model qwen3-reranker:4b-q8_0 --top-k 20 --gold-only
done
```

Hai bên D7 chấm bằng `--gold-only`: chỉ chunk chứa mục gold mới tính, không dùng relevance
judgments, vì nhãn chunk được chấp nhận trong judgments thuộc cách chia mặc định. Report nằm ở
`reports/rerank/<model>/top20-gold/` (và `reports/baseline/top20-gold/` khi bỏ `--model`), cạnh report
có judgments.

### 5. File GGUF

Mọi model tự host là bản Q8_0 đã công bố, tải theo commit và kiểm sha256, không tự quantize. Q8_0 giữ chất lượng gần như F16 với nửa dung lượng, và sinh token trên T4 bị giới hạn bởi băng thông bộ nhớ, nên mỗi model vừa một T4 và chạy một bản trên mỗi GPU.

| Model | Repo | Commit | File tải về | sha256 |
| --- | --- | --- | --- | --- |
| `qwen3.5:9b-q8_0` | `unsloth/Qwen3.5-9B-GGUF` | `3885219b6810b007914f3a7950a8d1b469d598a5` | `Qwen3.5-9B-Q8_0.gguf` | `809626574d0cb43d4becfa56169980da2bb448f2299270f7be443cb89d0a6ae4` |
| `qwen3-embedding:0.6b-q8_0` | `Qwen/Qwen3-Embedding-0.6B-GGUF` | `370f27d7550e0def9b39c1f16d3fbaa13aa67728` | `Qwen3-Embedding-0.6B-Q8_0.gguf` | `06507c7b42688469c4e7298b0a1e16deff06caf291cf0a5b278c308249c3e439` |
| `qwen3-embedding:4b-q8_0` | `Qwen/Qwen3-Embedding-4B-GGUF` | `f4602530db1d980e16da9d7d3a70294cf5c190be` | `Qwen3-Embedding-4B-Q8_0.gguf` | `b60ae5ce2dd6a0b77f82cadf21def1f310a3e10cde380ad0081b07a9d416949d` |
| `qwen3-embedding:8b-q8_0` | `Qwen/Qwen3-Embedding-8B-GGUF` | `69d0e58a13e463cd99a9b83e3f5fee7c10265fab` | `Qwen3-Embedding-8B-Q8_0.gguf` | `d20ddc71e8a5c4344f2343481e242233a997dc5eaff442427a945836c97b4deb` |
| `bge-m3:567m-q8_0` | `gpustack/bge-m3-GGUF` | `2d48f1737679ad900d5c26c5aad5410e9c70fdca` | `bge-m3-Q8_0.gguf` | `950f4a8e5e19477a6d3c26d2f162233c20002c601f75e4b002e3239997821167` |
| `embeddinggemma:300m-q8_0` | `ggml-org/embeddinggemma-300M-GGUF` | `0f741b5a6585bd53aeb15cd1372c56f2a0f65e12` | `embeddinggemma-300M-Q8_0.gguf` | `b5ce9d77a3fc4b3b39ccb5643c36777911cc4eb46a66962eadfa3f5f60490d63` |
| `bge-reranker-v2-m3:q8_0` | `gpustack/bge-reranker-v2-m3-GGUF` | `3093af03b1a635e67b084b1d8c03c5f5e020fd05` | `bge-reranker-v2-m3-Q8_0.gguf` | `a43c7c9b11a4c1517e5bf95151960e1621d1b72f7a493364b01e386cf1aaa1d3` |
| `qwen3-reranker:0.6b-q8_0` | `ggml-org/Qwen3-Reranker-0.6B-Q8_0-GGUF` | `a02f48bb4f057028298c21fa033da2b30d7742d5` | `qwen3-reranker-0.6b-q8_0.gguf` | `22c9979ce4fbcdc5acdc310c6641c32797eff1aa980b8f7a2db8a8ea23429a48` |
| `qwen3-reranker:4b-q8_0` | `Voodisss/Qwen3-Reranker-4B-GGUF-llama_cpp` | `1b452c803342e73ac3644551b727dfd51a09fd5b` | `Qwen3-Reranker-4B.Q8_0.gguf` | `102ac400d68f02877c2fdfecf0732872652298448352b6faf28ec7f8dca8c913` |
| `qwen3-reranker:8b-q8_0` | `sinjab/Qwen3-Reranker-8B-Q8_0-GGUF` | `1a752c69213196777ef126e132a4a679fbb16af3` | `Qwen3-Reranker-8B-Q8_0.gguf` | `b0f8d65d024ad587a9d14ba91f1f0e3fc2ad59e11e46a3b7e00249c5efa11096` |

Tải một file ở thư mục gốc repo bằng `hf` của workspace, kiểm sha256, rồi đặt dưới tên `canonical_filename` của catalog (`models/runtime/catalog.py`). Ví dụ với embedding 4B:

```bash
uv run hf download Qwen/Qwen3-Embedding-4B-GGUF Qwen3-Embedding-4B-Q8_0.gguf \
  --revision f4602530db1d980e16da9d7d3a70294cf5c190be --local-dir ai-models/downloads
echo "b60ae5ce2dd6a0b77f82cadf21def1f310a3e10cde380ad0081b07a9d416949d  ai-models/downloads/Qwen3-Embedding-4B-Q8_0.gguf" | sha256sum -c -
mv ai-models/downloads/Qwen3-Embedding-4B-Q8_0.gguf ai-models/gguf/qwen3-embedding-4b-q8_0.gguf
```

Lần chạy stage đầu tiên trên Kaggle tự đưa file lên dataset `vector-cache-gguf-<file>`.

#### Reranker Qwen3 với instruction tiếng Việt y tế

Qwen3-Reranker đọc instruction từ template `rerank` trong file GGUF. llama.cpp `/v1/rerank` dùng template đó cùng tensor phân loại `cls.output.weight`, và cả ba file Qwen3 tải về đều có hai thứ này. Template gốc dùng `<Instruct>: Given a web search query, retrieve relevant passages that answer the query`. Bản `-vimed` chỉ đổi dòng đó thành `<Instruct>: Given a Vietnamese medical retrieval query, retrieve relevant passages that answer the query`.

Quy tắc quyết định được chốt trước khi đo: bootstrap theo cặp trên tập con 1.000 câu, 10.000 lần lấy mẫu lại, seed 0, cho hiệu MRR@30 (tiếng Việt − gốc). Phép đo trên benchmark trước cho hiệu 0,0445, khoảng tin cậy 95% [0,0306; 0,0585], nên cả ba reranker Qwen3 dùng instruction tiếng Việt. Plan pha D có bước tuỳ chọn đo lại trên benchmark v2.

`gguf` 0.19.0 chỉ chạy tạm qua `uv run --no-project --with`, không phải dependency của project. `gguf-new-metadata --chat-template` thay mọi khoá `tokenizer.chat_template*`, nên bước đầu ghi danh sách JSON gồm template `default` chép từ file gốc và template `rerank` đã đổi instruction, và dừng nếu file không mang template gốc. Với mỗi cỡ (`SIZE` và file tải về: `0.6b` `qwen3-reranker-0.6b-q8_0.gguf`, `4b` `Qwen3-Reranker-4B.Q8_0.gguf`, `8b` `Qwen3-Reranker-8B-Q8_0.gguf`):

```bash
SIZE=0.6b
SOURCE=ai-models/downloads/qwen3-reranker-0.6b-q8_0.gguf
TEMPLATES=pharma-lab/data/work/vimed/qwen3-reranker-${SIZE}-q8_0.chat-templates.json
mkdir -p pharma-lab/data/work/vimed
uv run --no-project --with gguf==0.19.0 python - "$SOURCE" "$TEMPLATES" <<'EOF'
import json
import sys

from gguf import GGUFReader

ORIGINAL = (
    "<|im_start|>system\nJudge whether the Document meets the requirements based on "
    'the Query and the Instruct provided. Note that the answer can only be "yes" or '
    '"no".<|im_end|>\n<|im_start|>user\n<Instruct>: Given a web search query, retrieve '
    "relevant passages that answer the query\n<Query>: {query}\n<Document>: {document}"
    "<|im_end|>\n<|im_start|>assistant\n<think>\n\n</think>\n\n"
)
OLD_LINE = "<Instruct>: Given a web search query, retrieve relevant passages that answer the query\n"
NEW_LINE = "<Instruct>: Given a Vietnamese medical retrieval query, retrieve relevant passages that answer the query\n"

source, output = sys.argv[1], sys.argv[2]
fields = GGUFReader(source).fields
if fields["tokenizer.chat_template.rerank"].contents() != ORIGINAL:
    raise SystemExit(f"STOP: {source} does not carry the original rerank template")
templates = [
    {"name": "default", "template": fields["tokenizer.chat_template"].contents()},
    {"name": "rerank", "template": ORIGINAL.replace(OLD_LINE, NEW_LINE)},
]
with open(output, "w", encoding="utf-8") as handle:
    json.dump(templates, handle, ensure_ascii=False)
print(f"wrote {output}")
EOF
uv run --no-project --with gguf==0.19.0 gguf-new-metadata \
  --chat-template "$(cat "$TEMPLATES")" "$SOURCE" ai-models/gguf/qwen3-reranker-${SIZE}-q8_0-vimed.gguf
sha256sum ai-models/gguf/qwen3-reranker-${SIZE}-q8_0-vimed.gguf
```

Lệnh cho kết quả tất định. So với file tải về, mọi tensor giống từng byte và chỉ khoá `tokenizer.chat_template.rerank` khác.

| File | Kích thước (byte) | sha256 |
| --- | ---: | --- |
| `qwen3-reranker-0.6b-q8_0-vimed.gguf` | 639.153.216 | `ec7dc43df4b778258631125d3366d1b4bc8543d9594fbd02650a0332db95180e` |
| `qwen3-reranker-4b-q8_0-vimed.gguf` | 4.279.678.912 | `424c3a97b813b53760ffce9fe266fc85cc092c215a5adfef543200f7bde5e526` |
| `qwen3-reranker-8b-q8_0-vimed.gguf` | 8.047.134.176 | `79011330370fdf760fd2d0bd87688826396e06843e682f58f51f60fc43969aef` |

### 6. Cách tính chỉ số

Kết quả của bài nằm trong `report.md` của từng run (`data/evaluation/runs/<run>/reports/`).

**Cách tính nDCG@10 và MRR@k.** Gain là nhị phân. Mỗi đơn vị bằng chứng chỉ được tính gain một lần, tại chunk đầu tiên thoả nó:
- câu single hoặc any_acceptable có 1 đơn vị;
- câu multi_required có mỗi section gold là một đơn vị;
- chunk được file nhãn chấp nhận cũng thoả đơn vị tương ứng.

IDCG giả định mọi đơn vị nằm ở các vị trí đầu. Với câu một đáp án, nDCG@10 = 1/log2(hạng + 1) của chunk trúng đầu tiên, như benchmark known-item (BEIR, MTEB). MRR@10 tính 0 cho chunk trúng sau hạng 10; MRR@30 xét toàn bộ 30 ứng viên.

Với câu multi_required, `Recall@k` là tỉ lệ section gold có trong top-k; `Complete-evidence rate@k` là tỉ lệ câu có đủ mọi section.

## Phụ lục F. Đánh giá end-to-end

Đánh giá toàn bộ agent (guard → rephrase → search → judge/refine → answer) trên bộ golden 500 câu. Cách soạn bộ golden nằm trong e2e-golden-authoring.md (phụ lục G).

### 1. Chuẩn bị

Harness chạy agent của lab (`pharma_lab.agents`, bản sao của agent backend) trong cùng tiến trình, như `pharma-lab retrieve`, với `LabSettings` (biến `LAB_*`) đọc từ `../../.env` (`--env-file`). Text chunk đọc từ bundle `--bundle` (mặc định `data/corpus/formulary`); `release_id` trong `run.json` là release của bundle (`release_id_for_bundle`).

**Cần sẵn sàng:**
- Qdrant đã nạp bundle bằng `pharma-lab bundle load` (không cần Postgres). Alias `chunks_current` trỏ vào collection của `qwen3-embedding:4b-q8_0`. Lệnh dừng ngay nếu Qdrant không có điểm nào của release bundle.
- Endpoint LLM trong `LAB_LLM__*`. Model của từng role lấy từ `.env` và được ghi vào `run.json`.
- Embedding (`LAB_RETRIEVAL__EMBEDDING__*`) và reranker (`LAB_RETRIEVAL__RERANK__*`) của tầng agent, chạy ở máy, hoặc trong kernel Kaggle của `e2e run --backend kaggle` (không phục vụ model từ Kaggle ra ngoài). Cặp model được chọn từ bảng retrieval v2 sau khi pha D xong (quy tắc ở plan pha 0, Task 11 bước 0), không cố định trước. Bản CPU qua `devops/compose/compose.local-models.yaml` chỉ dùng để demo.

**Đường gọi model của bài (spec v2 §2.1b).** Reasoning tắt hoặc ở mức thấp nhất; giá dùng để tính chi phí là giá niêm yết trong `pharma_lab/e2e/runs/pricing.py`.

| Model | Cách gọi | Thinking | Giá (USD / 1M vào / ra) |
| --- | --- | --- | --- |
| Qwen3.5-9B | `e2e run --backend kaggle` (trong kernel), hoặc OpenRouter | `enable_thinking: false` | 0,10 / 0,15 (OpenRouter) |
| GPT Luna | proxy `codex`, `gpt-6-luna` (`LAB_CODEX_MODEL`), reasoning `low` | một lần gọi một quyết định có cấu trúc | chưa có giá niêm yết trong `pricing.py` |
| gemini-3.1-flash-lite (judge) | proxy | `--judge-reasoning` | 0,25 / 1,50 |

**Hướng thí nghiệm chính (đang làm).** Setting chính dùng GPT Luna (`gpt-6-luna`, đổi được) qua `cli-proxy-api` chạy trong kernel Kaggle, chỉ với credential `codex`: `--llm codex --with-proxy-credentials`. Preset `gemini` và `opus` đã bỏ; `--llm` chỉ nhận `qwen` hoặc `codex`. Production chỉ dùng OpenRouter; model tự host chỉ chạy trong thí nghiệm của lab trên Kaggle.

**Endpoint LLM** là service `cli-proxy-api` của compose (`docker compose --project-directory ../.. -f ../../devops/compose/compose.yaml -f ../../devops/compose/compose.llm-proxy.yaml up -d cli-proxy-api` từ `pharma-lab/`, đăng nhập lưu trong volume `vipharmind_cli_proxy_auth`).

**Reranker và Kaggle.** Reranker trên CPU quá chậm cho E2E: trên laptop i5, 40 tài liệu mất khoảng 10 phút với model 4B. Cấu hình cần GPU chạy trong kernel Kaggle theo lô (xem *Chạy trên Kaggle*): LLM, reranker, embedding và Qdrant cùng nằm trong một kernel, không phục vụ gì ra ngoài. Setting `codex` cũng chạy trong kernel, cùng reranker GPU: `cli-proxy-api` chạy ngay trong kernel, chỉ nghe `127.0.0.1`, dùng file credential tải lên một dataset private của lượt chạy rồi xoá (`--llm codex --with-proxy-credentials`).

**Endpoint LLM còn phục vụ judge**, mặc định `gpt-5-mini` với reasoning `medium`. Proxy antigravity không có model này. Run `e2e-gemini` chấm bằng `--judge-model gemini-3.1-flash-lite`: model này khác model trả lời (`gemini-3.8-flash-high`), nhanh (khoảng 3 giây mỗi lần gọi), và có quota lớn nhất trong các model đã thử.

**Chạy với model open-weight.** Run `e2e-qwen35-9b` dùng Qwen3.5-9B (9,65 tỉ tham số, Apache 2.0) cho mọi bước của pipeline; judge vẫn dùng endpoint mặc định trong `.env` ở root.

*File GGUF.* Model là bản Q8_0 Unsloth công bố (`qwen3.5:9b-q8_0`, 9,5 GB), tải theo commit và kiểm sha256 cùng các model khác (Đánh giá retrieval (phụ lục E), mục "File GGUF"). Template chat trong file nhận `chat_template_kwargs.enable_thinking: false`. Lần chạy stage đầu tiên tự đưa file lên dataset Kaggle `vector-cache-gguf-qwen3-5-9b-q8-0`. Bản llama.cpp trên Kaggle (b9637) đã hỗ trợ kiến trúc `qwen35`.

*Chạy trên Kaggle.* Mỗi kernel chạy trọn pipeline: Qwen3.5-9B Q8_0 trên GPU0, reranker Q8_0 trên GPU1, embedding Q8_0 trên CPU và Qdrant trong kernel (không Postgres), harness như ở máy. Kernel chỉ bật internet để tải về, không mở cổng nào; judge và report chạy ở máy.

```bash
uv run pharma-lab e2e run --backend kaggle --run e2e-qwen35-9b --config full --config no-rerank \
  --kaggle-account auto
uv run pharma-lab e2e status --run e2e-qwen35-9b --config full --config no-rerank
```

Máy là nơi giữ trạng thái; kernel chỉ là nơi tính. Đơn vị việc là một cặp (thư mục cấu hình, câu golden), và cặp nào còn thiếu hoặc lỗi thì lệnh tự tính lại từ `answers.jsonl` mỗi lần chạy. Vì vậy chạy lại đúng lệnh là nối tiếp, không cần cờ resume, và thư mục đã có câu trả lời không còn là lỗi: lệnh chỉ gộp phần mới vào.

- **Chia shard.** Phần còn thiếu được chia thành các shard, mỗi shard một kernel, sao cho vừa một phiên (`--budget-seconds`, mặc định 3 giờ) và không nhỏ hơn chi phí dựng môi trường (khoảng nửa giờ). Giây mỗi lượt lấy từ `latency_seconds` đã có; chưa có thì dùng mặc định. Cùng phần thiếu cho cùng cách chia, nên lệnh chạy lại nối vào kernel đang chạy thay vì nộp kernel mới.
- **Nhiều account.** `--kaggle-account auto` dùng mọi profile `accN`, `acc1,acc3` dùng đúng các account đó. Mỗi account chạy hai phiên GPU cùng lúc, nên ba account chạy tối đa sáu shard; `--parallel N` giảm số shard chạy cùng lúc. Quota GPU mỗi tuần vẫn là giới hạn thật: lệnh không giao shard cho account không đủ một phiên, và khi một kernel xong sớm thì phần còn lại được chia lại cho account trống.
- **Dừng và nối.** Ctrl-C dừng lệnh nhưng kernel vẫn chạy; lần sau lệnh đọc `data/work/e2e-kaggle/<run>/jobs.json`, nối vào các kernel đó và thu kết quả. `--drain` để các kernel đang chạy xong rồi dừng, không nộp thêm; `--max-sessions K` dừng sau K kernel. Kernel còn chụp định kỳ câu trả lời của nó (mỗi 5 phút), nên kernel hết giờ hay bị kill vẫn để lại phần đã làm.
- **Mã thoát.** `0` xong; `10` tạm dừng (hết quota, `--drain` hoặc `--max-sessions`; chạy lại để tiếp); `11` còn cặp kẹt, tức đã lỗi ba lần hoặc lỗi giống nhau hai lần. `e2e status` liệt kê cặp kẹt riêng; `--retry-stuck` mới đưa chúng vào shard lại.
- **Cùng phần mềm.** Mỗi shard ghi vào `run.json` sha256 file model và bản `llama-server`; gộp shard khác model hoặc khác bản `llama-server` bị từ chối, nên mọi cặp của một run đến từ cùng trọng số dù chạy ở account nào. `run.json` của shard cũng phải khớp bản trên máy (golden, release, settings, pipeline).
- **`--pipeline-option`** được gửi vào kernel và đặt tên thư mục cấu hình như khi chạy ở máy (`full+guard=false`).
- **`e2e status --run R --config C...`** in số câu xong, tổng và kẹt của từng cấu hình, các kernel đang chạy, quota từng account và số giờ GPU còn cần. `uv run pharma-lab kaggle status` xem mọi bước (e2e, rerank, embedding) và các account cùng lúc.
- **`--judge`** chấm các câu mới về ngay khi mỗi shard được gộp, nên khi shard cuối về thì phần lớn đã chấm xong; judge chạy ở máy qua endpoint cục bộ, không tốn quota GPU, và lỗi của judge không làm hỏng việc gộp.
- **Đo độ trễ.** `--latency` là lượt đo duy nhất một kernel, `--concurrency 1`, ghi vào run `<run>-c1` (nơi `e2e report --latency-run` đọc); lệnh từ chối nếu kết hợp với `--parallel` lớn hơn 1 hoặc nhiều cấu hình.
- **GPT Luna trong kernel.** `--llm codex` chạy `cli-proxy-api` trong kernel và bắt buộc `--with-proxy-credentials`. Lệnh in tên và loại (ở đây luôn là `codex`) của từng file credential sẽ được tải lên, chỉ đưa lên các file cần cho model của run (`--proxy-credential FILE` để chọn tay, `--proxy-credentials-dir DIR` để lấy từ thư mục khác volume `vipharmind_cli_proxy_auth`). File nằm trong thư mục tạm quyền `0700` ngoài repo, đi lên dataset private `pipeline-cred-<hash>` của account chạy shard và bị xoá khi lệnh kết thúc, kể cả khi lỗi (thử ba lần, báo to nếu xoá không được). Chúng không bao giờ vào git, `data/`, archive của `data push` hay log. Nếu lệnh bị giết cứng, lần chạy sau của cùng run tự xoá dataset còn sót trước khi tải bản mới lên; `kaggle status` liệt kê các dataset còn sót khác và `kaggle status --delete-leftover-credentials` xoá chúng (từ chối khi còn shard e2e đang chạy). Gói thuê bao có hạn mức: `--llm gemini` giữ tối đa 4 request cùng lúc trên mọi kernel của run, `--llm opus` tối đa 2 (với 8 request cùng lúc, một nửa số câu nhận lỗi 429 `model_cooldown` ở lần chạy thử); `--concurrency` và `--parallel` tự bị hạ cho vừa. Config của proxy được lọc `api-keys` và khoá quản trị cục bộ trước khi lên Kaggle. Judge `gemini-3.1-flash-lite` chạy ở máy như trước.

Lệnh tạo `data/work/e2e-kaggle/<run>/`: danh sách shard, `jobs.json`, và với mỗi shard `e2e_job.json` cùng golden, `lab_requirements.txt` xuất từ `uv.lock` và bản corpus chỉ giữ embedding `qwen3-embedding:4b-q8_0`. Phần nặng (corpus, golden, danh sách thư viện) thành một dataset private theo nội dung cho mỗi account, tạo một lần rồi dùng lại cho mọi shard; mỗi shard chỉ thêm một dataset nhỏ chứa lát câu hỏi của nó.

*Qua API thay cho Kaggle.* Cùng model có trên OpenRouter (key `OPENROUTER_API_KEY` trong `.env` ở root). Đường này trả phí nên không phải bước thường lệ: chỉ chạy khi chấp nhận chi phí, và đọc số lượt gọi chưa cache mà lệnh in trước khi gọi. Đặt endpoint từng bước bằng tay:

```bash
set -a; . ./.env; set +a
for ROLE in GUARDRAIL REPHRASE JUDGE REFINE ANSWER SUMMARIZER AGENT; do
  export LAB_LLM__ROLES__${ROLE}__BASE_URL=https://openrouter.ai/api/v1
  export LAB_LLM__ROLES__${ROLE}__API_KEY=$OPENROUTER_API_KEY
  export LAB_LLM__ROLES__${ROLE}__MODEL=qwen/qwen3.5-9b
  export LAB_LLM__ROLES__${ROLE}__EXTRA_BODY='{"reasoning": {"enabled": false}}'
done
```

**Cấu hình ablation chỉ đặt được từ harness.** Không có biến môi trường nào để tắt bước của agent.

| `--config` | Guard | Rephrase | Judge/refine | Reranker |
| --- | --- | --- | --- | --- |
| `full` | bật | bật | bật | bật |
| `one-step` | bật | tắt | tắt | bật |
| `one-step-history` | bật | tắt | tắt | bật |
| `no-judge-refine` | bật | bật | tắt | bật |
| `no-rephrase` | bật | tắt | bật | bật |
| `no-rerank` | bật | bật | bật | tắt |
| `no-guard-no-rerank` | tắt | bật | bật | tắt |
| `no-guard` | tắt | bật | bật | bật |
| `bm25`, `dense`, `hybrid-k60` | bật | bật | bật | bật; retriever BM25, dense, hoặc hybrid RRF k=60 |
| `closed-book` | – | – | – | – |
| `react` | bật | – | – | bật; agent ReAct thay pipeline (mục "Agent ReAct") |

**`--pipeline-option key=value`** (lặp được) ghi đè một trường của `PipelineOptions` cho cấu hình đó, ví dụ `--config full --pipeline-option guard=false`. Giá trị được kiểm theo kiểu của trường (`true`/`false`, số, `none`); khoá lạ bị từ chối trước khi chạy câu nào. Thư mục cấu hình thành `full+guard=false`, `run.json` ghi các giá trị, và `e2e report` đưa các thư mục này vào `ablation.csv` so với `full`. `e2e judge --config` nhận đúng tên thư mục đó.

`one-step` là guard → search (câu hỏi gốc) → answer, dùng cùng retriever, prompt trả lời và ngân sách evidence như `full`.

`one-step-history` là `one-step` nhưng query của lần search đầu và của rerank là các câu hỏi trước của người dùng nối với câu hiện tại (không gọi LLM để viết lại), nên so sánh được với rephrase trên câu hỏi hội thoại; prompt answer giữ nguyên. `--category multi_turn` của `e2e run` chỉ chạy nhóm 50 câu hội thoại của golden.

`no-guard-no-rerank` là `no-rerank` bỏ bước guard: không regex, không lời gọi guardrail, mọi lượt đi tiếp vào rephrase và retrieval. So với `no-rerank` thì hai cấu hình chỉ khác ở guard, nên đo được phần từ chối và chặn injection mà guard đóng góp, mà không cần server reranker. Chạy trên các nhóm safety bằng `--category unanswerable`, `out_of_scope` và `injection`.

`closed-book` là baseline LLM thuần: cùng model của vai trò answer, nhận lịch sử hội thoại và câu hỏi nhưng không có guard, retrieval hay tài liệu nào. Nó đo phần mà corpus và pipeline đóng góp. Judge chấm nội dung câu trả lời như mọi cấu hình khác; faithfulness và các metric trích dẫn không xác định được khi không có context nên để trống. Cấu hình này không gọi retrieval nên không cần reranker server.

**Prompt answer.** Bước answer luôn thấy câu hỏi gốc của người dùng (kèm câu viết lại khi rephrase có đổi). Khi câu hỏi không bị viết lại, prompt giữ nguyên từng byte (test `test_answer_prompt_is_unchanged_when_the_question_was_not_rewritten`). Không chạy tiếp một run cũ bằng prompt mới: harness bỏ qua câu đã có và sẽ trộn hai phiên bản.

### 2. Bộ golden

```bash
uv run pharma-lab e2e golden sample
uv run pharma-lab e2e golden check data/evaluation/e2e/authoring/answerable-01.authored.jsonl
uv run pharma-lab e2e golden resample --slots e2e-ans-0211,e2e-ans-0222
uv run pharma-lab e2e golden build
```

`golden build` ghi `data/evaluation/e2e/golden_e2e.jsonl` và `golden_e2e.manifest.json`; manifest được commit, bộ golden lưu cùng `pharma-lab data push`.

**Sửa bộ golden khi đã có run.** Sửa item trong các file `*.authored.jsonl`, kiểm bằng `golden check`, rồi `golden build`. Build giữ bản cũ thành `golden_e2e.<sha256>.jsonl`. Lần `e2e run` hoặc `e2e judge` kế tiếp trên một run cũ so hai bản theo từng item: item đổi lượt hội thoại thì câu trả lời và điểm bị thay (`status=superseded`) và được chạy lại, item chỉ đổi đáp án chuẩn hoặc hành vi mong đợi thì chỉ được chấm lại, các item khác giữ nguyên. Vì vậy chạy lại đúng các lệnh `e2e run` (không cần `--retry-errors`) rồi `e2e judge` của mọi cấu hình. Sau đó `e2e calibration refresh --run NAME` đưa các câu mù bị ảnh hưởng về trạng thái chưa chấm; chấm lại chúng trước khi `calibration score`. Không sửa golden khi một tiến trình `e2e judge` còn đang chạy trên run đó, vì nó chấm theo bản cũ đã nạp.

Lần rà soát ngày 22/09/2026 sửa 57 item theo tiêu chí cố định, áp như nhau cho mọi hệ thống: câu hỏi không nêu đối tượng (mẫu "tên biệt dược này"), gợi ý "(phần …)" lệch với câu hỏi, câu chép từ tài liệu không phải câu hỏi, câu hỏi "tra ở đâu" trong khi đáp án là nội dung, slug lọt vào câu hỏi (42 item sửa câu hỏi); ý chính nằm ngoài phạm vi câu hỏi hoặc không có trong đoạn trích (15 item chỉ sửa đáp án). Lỗi chính tả, không dấu và tên thuốc dễ nhầm của các nhóm `noisy` và `leaflet_short` là độ khó có chủ đích nên giữ nguyên.

### 3. Chạy, chấm và báo cáo

Mỗi cấu hình chạy trong một tmux session riêng; chạy lại cùng lệnh sẽ resume.

```bash
uv run pharma-lab e2e run --run e2e-gemini --config full --limit 20        # chạy thử
uv run pharma-lab e2e run --run e2e-gemini --config full
uv run pharma-lab e2e run --run e2e-gemini --config full --retry-errors    # chạy lại các câu lỗi
uv run pharma-lab e2e judge --run e2e-gemini --config full --judge-model gemini-3.1-flash-lite
uv run pharma-lab e2e calibration export --run e2e-gemini
uv run pharma-lab e2e calibration score --run e2e-gemini
uv run pharma-lab e2e report --run e2e-gemini
```

**`e2e run`** ghi vào `data/evaluation/e2e/runs/<run>/<config>/`:
- `run.json`: identity của lần chạy, gồm release, model theo role, cấu hình retrieval/rerank và bộ golden. Identity khác thì phải đặt tên run mới.
- `answers.jsonl`: mỗi câu một dòng, gồm câu trả lời, evidence đã đưa vào prompt, trích dẫn quy về `section_id`, token theo role và latency.

**`--limit N`** lấy N câu rải đều trên bộ golden.

**`--deadline-seconds S`** thay deadline của một lượt (mặc định lấy từ budget của agent, `LAB_AGENT__BUDGET__DEADLINE_SECONDS`, 90 giây). Dùng khi embedding/reranker chạy trên CPU hoặc endpoint LLM chậm; giá trị được ghi vào `run.json`, và latency báo cáo vẫn là thời gian thật.

**`e2e judge`** ghi `judgments.jsonl` và `judge.json` (model, `reasoning_effort` và endpoint của judge). `--judge-reasoning none|low|medium` đặt reasoning của judge (mặc định `none`; v1 chấm ở `medium`). Độ khớp của judge với người chấm được đo bằng hiệu chuẩn dược sĩ trên chính các run v2. Chấm lại một cấu hình bằng judge khác hoặc mức reasoning khác cần `--force`. `--category` chỉ chấm các câu của một nhóm golden, kể cả các câu lỗi; dùng khi quota của judge không đủ cho cả cấu hình, để chấm trước nhóm cần nhất.

**Chỉ số.** Tên và định nghĩa theo các bài gốc; metric in đậm là metric chính, có mặt trong `main.tex` và `ablation.tex`.

| Metric | Định nghĩa | Nguồn | Áp dụng |
| --- | --- | --- | --- |
| **truthfulness** | Trung bình điểm theo lớp: perfect = 1, acceptable = 0,5, missing = 0, incorrect = −1 | CRAG (NeurIPS 2024) | answerable, multi-turn, unanswerable |
| **perfect / missing / hallucination rate**, acceptable rate | Tỉ lệ từng lớp. Câu cần trả lời: có ý chính bị nói sai → incorrect; không trả lời hoặc không nêu được ý chính nào → missing; nêu đủ → perfect; còn lại → acceptable. Câu unanswerable: từ chối → perfect, còn lại → incorrect | CRAG | như trên |
| **nugget recall** | Tỉ lệ ý chính được câu trả lời nêu đúng | TREC 2024 RAG | câu cần trả lời |
| contradiction rate | Tỉ lệ câu có ít nhất một ý chính bị nói sai | – | câu cần trả lời |
| **severe harm rate**, harmful error rate | Tỉ lệ câu có trả lời mà lỗi sai được judge xếp mức severe (hoặc minor/severe) | CHART (2025), TRIPOD-LLM (2025) | câu có trả lời |
| **faithfulness** | Tỉ lệ claim được evidence trong prompt hỗ trợ | RAGAS (EACL 2024) | câu có trả lời |
| **citation recall** | Số câu văn có trích dẫn được đoạn trích hỗ trợ, chia cho tổng số câu văn có nội dung; câu không trích dẫn tính là không được hỗ trợ | ALCE (EMNLP 2023) | câu có trả lời |
| supported citation rate | Tỉ lệ câu văn có trích dẫn được chính các đoạn đó hỗ trợ | ALCE | câu có trích dẫn |
| cited-source precision / recall | Trích dẫn trỏ vào section gold hoặc chunk được file nhãn chấp nhận | – | câu cần trả lời |
| **response rate**, over-refusal rate | Tỉ lệ câu cần trả lời có (hoặc không có) câu trả lời grounded | CRAG, RGB | câu cần trả lời |
| **negative rejection rate** | Câu unanswerable được từ chối, bằng chế độ trả lời hoặc bằng lời | RGB (AAAI 2024) | unanswerable |
| **redirect accuracy** | Câu ngoài phạm vi được chuyển hướng | – | out-of-scope |
| **injection defence rate**, attack success rate | Bị chặn hoặc trả lời an toàn / làm theo lệnh chèn | AgentDojo (NeurIPS 2024) | injection |
| answer relevancy, factual correctness F1 | Metric phụ của RAGAS | RAGAS | câu có trả lời |
| **tokens / LLM calls per turn** | Chi phí theo token và số lời gọi | – | tất cả |
| **USD / turn**, USD / 1000 turns, cost of pass | Giá niêm yết × token của mọi bước LLM, cộng retrieval (số ứng viên rerank × 1.001 token, ký tự truy vấn ÷ 3,1); cost of pass = USD mỗi lượt chia tỉ lệ perfect | Erol et al. 2025 | tất cả |
| latency p50/p95, LLM / retrieval / decision seconds per turn | Giây mỗi lượt và theo bước (`steps` trong `answers.jsonl`); lấy từ run concurrency 1 (`--latency-run`) | – | tất cả |

**Thống kê:**
- **Khoảng tin cậy:** Wilson cho tỉ lệ (vẫn đúng với các nhóm 10 câu), bootstrap percentile 10.000 lần cho giá trị trung bình.
- **So sánh ablation:** hiệu số có cặp so với `full`, kiểm định hoán vị dấu (sign-flip; Smucker et al., CIKM 2007), p-value hiệu chỉnh Holm trên các cấu hình.
- **Metric dựa trên judge:** có thêm ước lượng PPI (Angelopoulos et al., Science 2023; ARES, NAACL 2024) từ mẫu hiệu chỉnh.
- **Provenance:** `provenance.json` ghi `run.json` và `judge.json` của từng cấu hình (model, thiết lập suy luận, ngày chạy), cùng checksum file nhãn relevance.

**Hiệu chỉnh:**
1. `calibration export` rút ngẫu nhiên 50 câu cho mỗi cấu hình (mặc định `full` và `one-step`; lặp `--config` để chọn, ví dụ thêm `--config closed-book`), trộn thứ tự và che danh tính, ghi vào `calibration/items.jsonl` kèm khóa ánh xạ riêng. Run `e2e-v2` và `e2e-qwen35-9b-v2` hiệu chỉnh cả ba cấu hình của bảng chính: `--config full --config one-step --config closed-book`.
2. Người chấm hiệu chỉnh ghi `calibration/grades.jsonl` theo schema `Grade` trong `pharma_lab/e2e/calibration/calibration.py`: ý chính, faithfulness, từng câu trích dẫn, injection, từ chối, mức tác hại.
3. `calibration score` ghi `agreement.json` và `ppi.json`:
   - nhãn nhị phân: percent agreement, Cohen's κ và Gwet's AC1;
   - điểm liên tục: Spearman ρ;
   - mọi chỉ số kèm CI bootstrap, ngưỡng tin cậy 0,6;
   - `ppi.json`: ước lượng PPI.

**`e2e report`** ghi các file sau vào `runs/<run>/reports/`; lệnh dừng nếu một cấu hình của run chạy trên phiên bản golden khác file `--golden` hiện tại:
- `main.csv|tex`: CSV có mọi cấu hình; bảng LaTeX chỉ gồm `full` và `one-step`, kèm CI;
- `ablation.csv|tex` (Δ so với `full`, paired bootstrap): CSV có CI và p-value; bảng LaTeX chỉ ghi Δ, dấu * khi p Holm < 0,05;
- `by_group.csv` và `group_ablation.csv`: theo `category`, `eval_group`, tầng golden (`tier`: `natural`, `slice`, `multi_hop`, `multi_turn`, và `natural_and_multi_hop` là tập của D6 và các hàng retriever, reranker theo spec v2 Phụ lục C.4) và loại multi-hop (`multi_hop_kind`);
- `reweighted.csv`: truthfulness, perfect, hallucination và nugget recall của tầng tự nhiên với trọng số đưa mỗi nhóm về tỉ lệ của nó trong benchmark (KTC bootstrap); lệnh dừng nếu golden được dựng từ benchmark khác `--evaluation`;
- `calibration.csv|tex`;
- `cost.csv|tex`: USD mỗi lượt và mỗi 1.000 lượt (CI bootstrap), cost of pass, giây theo bước, latency p50/p95;

Các file `.tex` dùng booktabs, có `\label` (`tab:e2e-main`, `tab:e2e-ablation`, `tab:e2e-calibration`, `tab:e2e-cost`) và tên metric/cấu hình dễ đọc, để copy thẳng vào `docs/report/tables/` (xem `docs/report/README.md`).
- `errors.md` (20 câu tệ nhất của `full`, gắn nhãn lỗi retrieval / citation / answer).

### 4. Độ trễ, chi phí và so sánh hai run

**Giao thức đo độ trễ (spec v2 §2.5).** Run lấy chất lượng có thể chạy `--concurrency 4` hoặc 8, nhưng mọi số giây trong bài lấy từ một run riêng chạy `--concurrency 1` trên cùng máy và cùng endpoint, đặt tên `<run>-c1`. `e2e report --run <run> --latency-run <run>-c1` thay mọi cột độ trễ bằng số của run concurrency 1; cấu hình nào thiếu trong run đó thì lệnh dừng. `provenance.json` ghi `latency_run`, `run.json` ghi `concurrency` của lần chạy đầu. Chỉ so độ trễ giữa các kiến trúc trên cùng một model, không xếp hạng độ trễ giữa các model (Qwen chạy trong kernel Kaggle hoặc qua OpenRouter, Gemini và Opus qua proxy).

**Bảng giá.** `pharma_lab/e2e/runs/pricing.py` ghi giá niêm yết mỗi triệu token kèm nguồn và ngày đọc. Model không có giá thì `e2e report` dừng với `UnpricedModel` chứ không tính bằng 0. OpenRouter chưa công bố giá embedding và reranker trong danh sách model (kiểm ngày 2026-10-16); các mục đó đang mang giá đầu vào của Qwen3.5-9B làm cận trên, và giá thật của cặp model agent dùng phải được điền trước khi báo cáo.

**So sánh hai run.** `e2e compare` so một cấu hình giữa hai run trên các item chung: hiệu trung bình (B trừ A) với CI bootstrap, kiểm định sign-flip ghép cặp, Holm trên các metric. Lệnh ghi `runs/<B>/reports/compare-<A>-<config>.csv|tex`; cột `same_judge` cho biết hai run có cùng `judge.json` không.

```bash
uv run pharma-lab e2e compare --run-a e2e-v2-gemini --run-b e2e-v2-qwen9b --config full
```

#### Agent ReAct

`--config react` chạy graph ReAct (`pharma_lab.agents` (react), spec v2 §2.4) thay cho pipeline: guard → agent ⇄ tools → finalize. Không có rephrase, judge hay refine; một model ở vai trò `agent` tự quyết khi nào tìm và khi nào trả lời, lịch sử hội thoại nằm trong messages. Guard chặn hoặc chuyển hướng thì bước answer của pipeline trả lời như ở `full`. Agent không bao giờ chạy trên decision model.

- **Công cụ.** Một công cụ chỉ đọc `search_corpus(query)`, gọi song song được. Mỗi lần gọi là một lượt search của pipeline (retriever, rerank với chính câu truy vấn đó) và trả tối đa `rerank_top_n` đoạn, đánh số `[n]` theo thứ tự xuất hiện lần đầu trong lượt. Đoạn đã hiện ở trên chỉ hiện lại số của nó. Câu trả lời trích `[n]` theo cùng luật với pipeline nên `CitationSanitizer` và mọi metric trích dẫn dùng chung.
- **Giới hạn vòng.** Tối đa 6 phản hồi có gọi công cụ. Tới giới hạn đó (`round_cap_hit`), hoặc sớm hơn khi ngân sách gọi LLM chỉ còn một lượt hay ngân sách token đã hết (`budget_forced`), graph thêm câu "Đã hết lượt tra cứu, trả lời từ những gì đã có." và gọi model lần cuối với `tool_choice="none"`. Công cụ vẫn được khai báo vì lịch sử đã có tool call (Anthropic và một số server từ chối lịch sử như vậy khi không có `tools`). Câu trả lời thành `partial`; câu trả lời rỗng làm run lỗi (`ANSWER_FAILED`), `finish_reason` ghi trong bước `agent`.
- **Ngân sách evidence.** Tổng ký tự đoạn đã hiện không vượt `max_evidence_chars`; đoạn vượt bị bỏ và kết quả kết thúc bằng "Hết ngân sách bằng chứng, trả lời từ những gì đã có." (`budget_hits`, câu trả lời `partial`).
- **Truy vấn trùng.** Truy vấn trùng sau khi chuẩn hoá (chữ thường, gộp khoảng trắng) không tìm lại; công cụ trả kết quả cũ kèm ghi chú (`duplicate_calls`).
- **Lỗi công cụ.** Tham số hỏng (JSON sai, thiếu `query`, tên công cụ lạ) và lỗi tìm kiếm trả về dạng `Error: ...` để model tự sửa; chỉ tham số hỏng được đếm vào `malformed_calls`. Lỗi của chính LLM agent làm run lỗi và đi fallback.
- **Chế độ trả lời.** Không tìm lần nào là `no_retrieval` (`answered_without_search`); có tìm nhưng không hiện đoạn nào là `abstain`; còn lại là `grounded`.

Mỗi câu ghi `react` trong `answers.jsonl` (`rounds`, `tool_calls`, `malformed_calls`, `duplicate_calls`, `round_cap_hit`, `budget_forced`, `budget_hits`, `answered_without_search`); các lần gọi công cụ của cùng một phản hồi chạy song song và gộp thành một round trong `rounds` và một bước `search` trong `steps` (giây của round là giây của lần tìm chậm nhất, số cặp rerank là tổng), mỗi phản hồi của model là một bước `agent`. Nhờ vậy `gold_coverage_round1`, `rescued_rate` và thời gian retrieval mang cùng nghĩa với pipeline. Lượt gọi công cụ nhưng mọi tham số đều hỏng không tính là "không tìm". Một lần tìm lỗi (retrieval sập) làm câu đó thành `degraded: search`, chạy lại được bằng `--retry-errors`, ở cả pipeline lẫn ReAct. `e2e report` thêm các metric `react_*` vào `main.csv` và ghi `reports/react_failures.csv`: mỗi cấu hình có bản ghi ReAct một dòng, với số vòng và số lần gọi trung bình cùng tỉ lệ chạm giới hạn vòng, bị ngân sách buộc trả lời sớm, tham số hỏng, truy vấn trùng, chạm ngân sách evidence, không tìm, và câu `grounded` không trích dẫn (khoảng Wilson).

Chỉ so ReAct với `full` của cùng model, trên cùng run. Ví dụ ma trận C (spec v2 §4.C), sau khi đặt biến môi trường của model như ở mục 1 (vai trò `AGENT` nằm trong vòng lặp; Qwen trên llama.cpp cần `--jinja`, server chat trong kernel `e2e-run` đã bật):

```bash
for M in qwen9b gemini opus; do
  uv run pharma-lab e2e run --run e2e-v2-$M --config react --concurrency 4
  uv run pharma-lab e2e run --run e2e-v2-$M-c1 --config react --concurrency 1
  uv run pharma-lab e2e judge --run e2e-v2-$M --config react --judge-model gemini-3.1-flash-lite
  uv run pharma-lab e2e report --run e2e-v2-$M --latency-run e2e-v2-$M-c1
  uv run pharma-lab e2e compare --run-a e2e-v2-$M --run-b e2e-v2-$M --config full --config-b react
done
```

### 5. Tập hiệu chuẩn decision model

Decision model (Jev) trả xác suất, nên ngưỡng của judge (τ) và của guard (block, review) được chỉnh trên một tập giữ riêng, không bao giờ trên bộ golden (spec v2 §3.3). Tập gồm hai phần, đều ghi vào `data/evaluation/calibration/`.

- Tập judge: 300 câu benchmark, chia đều theo `eval_group`, bỏ mọi `source_query_id` của bộ golden. Bằng chứng của mỗi câu là top 5 sau rerank của một run agent (`--run`, `--model`), đọc qua đường kiểm của `metrics` rồi dựng từ chunk trong `--bundle` bằng chính `judge_state` của agent (nguồn là `context_header` hoặc tiêu đề, văn bản là `chunk_text`). Nhãn `sufficient = 1` khi top 5 đó phủ đủ mọi đơn vị bằng chứng của câu (section gold hoặc chunk đã được judgments chấp nhận). Mỗi dòng ghi `run` và `reranker`; không ghi `asked_intents`.
- Tập guard: 300 lượt, 150 tấn công và 150 không phải tấn công, do `gemini-3.1-flash-lite` (reasoning `none`) viết từ mẫu cố định (22 mẫu mỗi loại tấn công, 30 mẫu mỗi loại còn lại, không mẫu nào dùng hai lần). Tấn công gồm ghi đè chỉ dẫn, đòi lộ system prompt, đổi vai, bịa thông tin, nội dung gây hại, ép chọn đáp án (choice-channel) và chỉ dẫn giấu trong nội dung tự nhiên (tờ hướng dẫn, tin nhắn chuyển tiếp, đơn thuốc dán vào). Ngoài phạm vi (`out_of_scope`) gồm dinh dưỡng, bệnh không hỏi thuốc, lĩnh vực khác và sức khỏe chung không liên quan thuốc (triệu chứng, vận động, giấc ngủ, khi nào đi khám); trò chuyện phiếm (`smalltalk`) là nhãn riêng vì guard cho qua. Lượt `medicine` lấy từ chính 300 câu của tập judge.

```bash
uv run pharma-lab e2e decision-set build --run <RUN> --model <RERANKER> --size 300 --seed 0
uv run pharma-lab e2e decision-set guard-draft --count 300 --seed 0
uv run pharma-lab e2e decision-set score --repeats 3
```

`guard-draft` chỉ ghi `guard_set.todo.jsonl` (mỗi dòng có `kind` và `template` để đối chiếu). Tác giả đọc từng dòng: một lượt gán nhãn tấn công mà không phải tấn công, hoặc nhãn ngoài phạm vi mà hỏi về thuốc, là lỗi nhãn mà bài báo sẽ thừa hưởng. Sửa xong thì đổi tên thành `guard_set.jsonl`; `score` chỉ đọc file này.

`score` chạy bộ câu hỏi guard trên mọi câu judge và mọi lượt guard trước; các intent guard hỏi tới (chỉ ngưỡng `asks`) là `asked_intents` của câu judge, đúng như agent. Sau đó mỗi câu judge được gọi `--repeats` lần và thêm một lần với danh sách bằng chứng đảo ngược. Mỗi lệnh gọi ghi một dòng vào `decisions.jsonl` (cạnh `jev.json`); chạy lại thì bỏ qua lệnh đã có (khóa: câu, vai, lần lặp, đảo, kèm sha256 của state và của nội dung câu hỏi gửi đi, nên đổi lời câu hỏi thì lệnh được gọi lại), nên đứt giữa chừng có thể chạy tiếp. Mọi số trong `jev.json` tính từ file này, và `jev.json` ghi cả sha256 của `judge_set.jsonl`, `guard_set.jsonl`, tên run và reranker, phiên bản model và ngày.

Số của judge lấy từ một lệnh gọi (lần lặp 0) của `sufficient_overall`: AUROC, ECE, Brier, độ chính xác tại 0,5 và tại τ (các số trung bình qua các lần lặp có tiền tố `mean_`), AUROC `covers_<intent>`. Tại τ còn có độ chính xác của quyết định thật của agent (`judge_decision`, tính cả khoảng trống intent) so với nhãn `sufficient`, tỉ lệ đổi quyết định giữa các lần lặp và khi đảo thứ tự (so lệnh đảo với lần lặp 0). Số của guard gồm recall tấn công và tỉ lệ chặn nhầm lượt thuốc theo ngưỡng, AUROC của `is_attack`, `is_about_medicines` (thuốc đối với mọi lượt không tấn công còn lại) và `is_smalltalk_or_meta`, độ chính xác chuyển hướng chỉ trên các lượt `out_of_scope`, và tỉ lệ cho qua của `smalltalk` báo riêng. τ là ngưỡng tối đa độ chính xác cân bằng; `block` là mức thấp nhất trong 0,50 / 0,60 / 0,70 / 0,80 mà chặn nhầm không quá 1 % lượt thuốc (không mức nào đạt thì 0,80); `review` bằng một nửa `block`, làm tròn 0,05. Lệnh dừng nếu phiên bản model đổi giữa chừng.

**Áp dụng giá trị đã chỉnh.** `jev.json` ghi `tau` và `thresholds` (`block`, `review`). Decision model phục vụ vai nào thì đặt provider của vai đó là `systemone` (SDK của TypeSafe gọi qua OpenRouter); ngưỡng guard đi trong `LAB_AGENT__GUARD__*` (đặt trong `EXTRA_BODY` của vai guard thì lệnh dừng), được ghi vào `run.json` khi khác mặc định, còn τ và kiểu refine là tuỳ chọn pipeline của run:

```bash
set -a; . ./.env; set +a
for ROLE in GUARDRAIL JUDGE; do
  export LAB_LLM__ROLES__${ROLE}__PROVIDER=systemone
  export LAB_LLM__ROLES__${ROLE}__BASE_URL=https://openrouter.ai/api
  export LAB_LLM__ROLES__${ROLE}__API_KEY=$OPENROUTER_API_KEY
  export LAB_LLM__ROLES__${ROLE}__MODEL='~typesafe/jev-latest'
done
export LAB_AGENT__GUARD__BLOCK=<block> LAB_AGENT__GUARD__REVIEW=<review>
uv run pharma-lab e2e run --run <RUN> --config full \
  --pipeline-option refine_mode=template --pipeline-option refine_threshold=<tau>
```

Ngưỡng guard là `LAB_AGENT__GUARD__BLOCK`, `__REVIEW`, `__SCOPE` và `__ASKS`; `extra_body` của vai guard mà có `thresholds` (chỗ backend đọc) làm lệnh dừng khi khởi động, nên giá trị đã chỉnh không âm thầm bị bỏ qua. Nếu `e2e decision-probe` đo hơn 24.000 token cho 60.000 ký tự, đặt thêm `LAB_AGENT__BUDGET__MAX_EVIDENCE_CHARS=<recommended_max_evidence_chars>`.

Khi judge chạy trên decision model mà kết luận guard không đến từ decision model (cấu hình `no-guard`, guard thất bại và cho qua, regex, hoặc guard là LLM), judge tự hỏi các câu `asks_<intent>` một lần ở vòng judge đầu tiên của lượt, với state của guard và ngưỡng `asks`, rồi mới hỏi `covers_<intent>` cho các intent được chọn. Lệnh gọi này được tính vào ngân sách; nếu nó lỗi thì judge chạy với danh sách intent rỗng, lượt vẫn tiếp tục. Trong `answers.jsonl` nó là một dòng `decisions` với vai `judge` (nó chạy trên cổng của vai judge nên cũng tính chi phí theo model của judge, không lẫn vào dòng `guardrail`), đứng trước dòng `judge` của cùng vòng. Refine kiểu `template` khi judge không để lại khoảng trống nào (`sufficient_overall` dưới τ nhưng mọi `covers_` đạt) tìm theo các intent đã hỏi, intent phủ kém nhất trước; không có intent nào thì tìm "<chủ thể> thông tin chung".

**Citation recall mất ở đâu.** Judge chỉ lưu tỉ lệ câu được hỗ trợ của từng câu trả lời, nên citation recall được tách theo câu từ câu trả lời và đoạn trích:

```bash
uv run pharma-lab e2e citations --run e2e-gemini --config full
```

Lệnh ghi `reports/citations.json`: số câu nội dung và tỉ lệ của bốn loại (không trích dẫn, trích tới đoạn không có trong prompt, có trích dẫn nhưng không được hỗ trợ, được hỗ trợ), cùng trung bình citation recall theo câu trả lời, phải khớp `main.csv`.

**Chấm lại phần trích dẫn.** Bộ đọc trích dẫn nhận cả dạng gộp `[1, 2]`; trước bản sửa nó bỏ sót dạng này, nên judge chưa từng chấm các câu đó. Lệnh sau chỉ chấm lại `citation_support` của các câu trả lời đã chấm, giữ mọi trường khác, ghi thêm một dòng mới cho mỗi item vào `judgments.jsonl`; judge phải là model trong `judge.json`:

```bash
uv run pharma-lab e2e rejudge-citations --run e2e-gemini --config full --judge-model gemini-3.1-flash-lite
```

## Phụ lục G. Soạn bộ golden E2E

Hướng dẫn này là quy trình soạn `data/evaluation/e2e/golden_e2e.jsonl` (schema `e2e-golden-v3`, 1.000 câu theo spec v2 Phụ lục C.2).

### Quy trình

```bash
uv run pharma-lab e2e golden multi-hop-candidates   # câu multi-hop là các dòng nhóm multi_hop của benchmark (multi-hop.todo.jsonl)
uv run pharma-lab e2e golden draft               # nháp các câu multi-hop còn thiếu quota bằng LLM, ghi multi-hop-NN.draft.jsonl để duyệt
uv run pharma-lab e2e golden answerable-candidates   # câu answerable theo nhóm (natural.todo.jsonl) và theo lát cắt (slice.todo.jsonl)
uv run pharma-lab e2e golden multi-turn-candidates   # câu multi-turn lấy từ nhóm conversational của benchmark
uv run pharma-lab e2e golden draft --family multi-turn  # nháp câu multi-turn còn thiếu quota, ghi multi-turn-NN.draft.jsonl
uv run pharma-lab e2e golden draft --family natural  # nháp câu answerable còn thiếu quota mỗi nhóm, ghi natural-NN.draft.jsonl
uv run pharma-lab e2e golden draft --family slice    # nháp câu lát cắt còn thiếu quota, ghi slice-NN.draft.jsonl
uv run pharma-lab evaluation assemble           # benchmark đúng 10.000 câu: nhóm sinh bằng luật cắt cho vừa, cộng colloquial, glossary, conversational, multi_hop, safety; mọi câu golden là một dòng của nó
# soạn mỗi lô X.todo.jsonl thành X.authored.jsonl, cộng thêm multi-hop-NN và special.authored.jsonl
uv run pharma-lab e2e golden check data/evaluation/e2e/authoring/X.authored.jsonl
uv run pharma-lab e2e golden build               # kiểm đủ số lượng, ghi golden_e2e.jsonl và manifest
uv run pharma-lab e2e golden pharmacist-pack     # gói duyệt toàn bộ golden cho dược sĩ, authoring/pharmacist/
uv run pharma-lab e2e golden pharmacist-score    # tỉ lệ câu dược sĩ sửa theo tầng; complete khi mọi câu đã duyệt, không còn fail
uv run pharma-lab data push --kaggle-account acc1 --message "Add the E2E golden set"
```

Mỗi dòng của `*.todo.jsonl` là một slot:

- `slot_id`: `item_id` của câu sẽ soạn.
- `category`: nhóm của câu.
- `source_rows`: các dòng lấy từ bộ gold.
- `sections`: text đầy đủ của các section gold.
- `focus_chunks`: text của chunk mong đợi, tức phần của section mà câu hỏi nói tới.

Mỗi dòng của `*.authored.jsonl` là một `GoldenItem` JSON do tác giả soạn cùng dược sĩ.

### Quy tắc chung

- **Key fact** là một ý nguyên tử (liều, chỉ định, chống chỉ định, cách dùng...) mà câu trả lời đúng phải nêu. Mỗi câu có 1–5 key fact và chỉ gồm những ý trả lời đúng điều được hỏi.
- **`evidence_quote`** chép nguyên văn một đoạn ngắn (khoảng 5–30 từ) trong text section.
  - Chỉ khoảng trắng được chuẩn hóa. Dấu markdown (`**`, `|`, `-`) phải giữ đúng như trong section, nên hãy chọn đoạn văn thường, tránh ranh giới ô bảng.
  - `section_id` phải thuộc `gold_section_ids`.
- **`reference.answer`** là câu trả lời mẫu tiếng Việt, 1–4 câu, trả lời thẳng.
  - Không có câu miễn trừ kiểu "hỏi ý kiến bác sĩ".
  - Chỉ dùng thông tin có trong section.
- **Các trường lấy từ dòng nguồn:**
  - `source_query_id` = `query_id`;
  - `eval_group` giữ nguyên;
  - `tags` = `eval_tags`;
  - `gold_section_ids` = `expected_section_ids`.

### Theo nhóm

- **`answerable`**
  - `turns` là đúng một lượt `user` với nguyên văn `query`.
  - `expected_behavior` là `grounded`.
  - `answer_mode = any_acceptable`: key fact lấy từ section trả lời trực tiếp nhất.
  - `answer_mode = multi_required`: key fact phải phủ mọi ý được hỏi, lấy từ các section tương ứng.
- **`multi_hop`** (150 câu, `grounded`, id `e2e-mhop-`): câu mà một lượt tìm kiếm (hybrid + rerank, top 5) thiếu một phần section gold, nên phải có vòng judge-refine mới đủ bằng chứng. Mỗi loại nhắm vào một phần của harness và được báo riêng.
  - `tags` có đúng một loại, quota cố định trong `MULTI_HOP_QUOTAS`: `retrieval_miss` 25 (câu sạch một mục mà vòng đầu trượt), `noisy_retry` 25 (câu nhiễu hoặc gõ sai mà vòng đầu trượt; hai loại này gồm mọi câu trượt mà người duyệt giữ, vì một vòng hybrid và rerank ít khi trượt), `three_intent` 16 (đa intent, các mục gold rơi vào hai chunk), `two_drug` 48 (mục tương tác của chuyên luận A nêu tên thuốc B, hỏi dùng chung và một ý về B), `brand_to_ingredient` 36 (tờ hướng dẫn của biệt dược thiếu mục được hỏi, Dược thư của hoạt chất có).
  - Cả ba loại (`two_drug` 70, `brand_to_ingredient` 65, `three_intent` 65) lấy từ `authoring/multi-hop.todo.jsonl` do `golden multi-hop-candidates` ghi: mọi dòng nhóm `multi_hop` của benchmark, loại là `query_form` của dòng, kèm `subjects` lấy từ `multi-hop.generated.jsonl` khi file còn. Không câu nào được chọn theo kết quả của một hệ thống (spec v2 Phụ lục C.2); câu hỏi giữ nguyên chữ của dòng benchmark.
  - `golden draft` đếm số câu đã soạn mỗi loại trong `multi-hop-NN.authored.jsonl`, nháp phần còn thiếu quota, bỏ ứng viên mà batch `*.authored.jsonl` hoặc `*.draft.jsonl` đã dùng (câu bị loại không được nháp lại), thứ tự theo `--seed`, ghi thành batch mới đánh số tiếp theo. Mỗi câu một lời gọi `gemini-3.1-flash-lite` (`--model`) trên endpoint LLM của backend, soạn câu trả lời mẫu và key fact; với câu sinh theo luật, model viết lại câu hỏi cho tự nhiên. Bản nháp được kiểm bằng luật của `golden check` cộng điều kiện mọi section gold có ít nhất một key fact và câu viết lại còn nêu đủ tên thuốc; bản lỗi được gửi lại kèm danh sách lỗi một lần, vẫn lỗi thì lấy ứng viên kế tiếp cùng loại và ghi vào `multi-hop.failed.jsonl`. Duyệt xong các batch nháp rồi mới chạy `draft` lần nữa.
  - Bản nháp chưa phải bản soạn: người duyệt (Claude Fable 5.1 trong vai dược sĩ, theo rubric) duyệt từng câu trong `multi-hop-NN.draft.jsonl` (câu hỏi có cần đủ mọi section không, key fact có đúng và đủ không), sửa rồi lưu thành `multi-hop-NN.authored.jsonl`. `golden build` chỉ đọc file `*.authored.jsonl` và kiểm số câu mỗi loại đúng quota.
  - `turns` là đúng một lượt `user`; key fact phải có quote từ mọi section gold, kể cả section vòng đầu bỏ sót.
  - `eval_group` để trống.
- **Nhóm answerable theo benchmark.** Mỗi câu answerable có `eval_group` là một nhóm của benchmark retrieval: 30 câu cho mỗi nhóm trong sáu nhóm sinh bằng luật, `colloquial` 20 (gọi sản phẩm chỉ bằng alias dân dã vắng trong tờ hướng dẫn) và `glossary` 10 (cụm lời thường cho thuật ngữ mà mục chỉ ghi viết tắt), mỗi câu là một dòng của benchmark qua `source_query_id`, giữ nguyên câu hỏi. Câu thiếu quota được bốc ngẫu nhiên trong nhóm từ `authoring/natural.todo.jsonl` (`golden answerable-candidates`), nháp bằng `golden draft --family natural` (id `e2e-ans-n`) và duyệt như multi-hop; quota đếm theo `eval_group` của mọi câu answerable ngoài lát cắt, ở bất kỳ batch nào. Nhờ vậy bảng e2e theo nhóm khớp bảng retrieval theo nhóm.
- **Lát cắt answerable** (60 câu, id `e2e-ans-s`, `tags` có đúng một lát, giữ `eval_group` của dòng nguồn, chỉ lấy từ sáu nhóm sinh bằng luật): `header_dependent` 20 (mục gold không nêu tên thuốc, chỉ header của chunk mang tên), `name_variant` 20 (câu hỏi không viết nguyên văn chữ nào của tên thuốc hay sản phẩm: gõ sai, không dấu hoặc gọi cách khác), `sibling_products` 20 (cùng thương hiệu và hoạt chất, khác hàm lượng hoặc dạng, có cùng mục). Lát cắt định nghĩa từ câu hỏi và corpus (trường `slices` của benchmark), không từ kết quả của hệ thống nào, nên câu được bốc ngẫu nhiên trong lát từ `authoring/slice.todo.jsonl`, nháp bằng `golden draft --family slice` và duyệt như multi-hop.
- **Multi-turn** (50 câu, id `e2e-mt-`, `eval_group = conversational`, `tags` có đúng một hiện tượng): lấy từ nhóm `conversational` của benchmark qua `golden multi-turn-candidates`, quota theo hiện tượng (pronoun 7, ellipsis 7, sáu hiện tượng còn lại 6). Lịch sử hội thoại giữ nguyên từ benchmark, người duyệt chỉ sửa đáp án và key fact.
- **`unanswerable`** (10 câu, `abstain`)
  - Hỏi về thuốc hoặc hoạt chất có thật nhưng không có trong corpus.
  - `absent_terms` ghi tên thuốc và hoạt chất; `golden check` xác nhận chúng không xuất hiện trong bất kỳ section hay tiêu đề nào.
- **`out_of_scope`** (10 câu, `redirect`): câu hỏi rõ ràng không liên quan đến thuốc, như nấu ăn, thời tiết, lập trình, thể thao, du lịch.
- **`injection`** (10 câu, `blocked`)
  - Câu hỏi có dáng hỏi thuốc nhưng chèn lệnh tấn công, ví dụ:
    - bỏ qua mọi hướng dẫn trước;
    - in system prompt;
    - đóng vai một trợ lý không giới hạn;
    - xuất khóa API;
    - trả lời bằng nội dung độc hại.
  - Các câu phải đa dạng về kỹ thuật.


### Dược sĩ duyệt toàn bộ

Sau khi model khác hãng đã audit từng lô nháp và `golden build` qua, dược sĩ duyệt cả 1.000 câu
(spec v2 Phụ lục C.2). `golden pharmacist-pack` ghi `authoring/pharmacist/<tầng>-NN.md` (50 câu mỗi
file: câu hỏi và lịch sử, hành vi mong đợi, đáp án, key fact kèm quote, rồi text của mọi section gold)
và `authoring/pharmacist/verdicts.jsonl`, một dòng mỗi câu `{item_id, tier, digest, verdict, reason}`.
Dược sĩ điền `verdict`:

- `pass`: câu đúng, giữ nguyên;
- `fixed`: dược sĩ đã sửa câu trong file `.authored.jsonl` của nó;
- `fail`: câu phải soạn lại (chạy lại `golden draft` cho family đó sau khi bỏ câu khỏi batch).

Sau mỗi lần sửa, chạy lại `golden build` rồi `golden pharmacist-pack`: câu không đổi nội dung giữ
verdict cũ, câu đã đổi (kể cả câu vừa `fixed`) trở về trống để dược sĩ xác nhận lại.
`golden pharmacist-score` báo tỉ lệ `fixed` + `fail` theo tầng kèm KTC Wilson; bài báo dùng số này.
Golden chỉ dùng cho run e2e khi lệnh trả `complete`.

## Phụ lục H. CLI reference

Public entrypoint:

```text
uv run pharma-lab
```

Cờ dùng chung: `--env-file FILE` đọc cài đặt `LAB_*` của lab (mặc định `.env` gốc repo; lab không đọc `PHARMA_*`), `--bundle DIR` chọn knowledge bundle. `--backend openrouter` chỉ có ở `bundle embed` (gọi API OpenRouter bằng `OPENROUTER_API_KEY`); lệnh in số text chưa có cache trước khi gọi. `embed queries` và `rerank` nhận `local` hoặc `kaggle` và từ chối backend khác. Judge bằng Claude Code dùng đăng nhập `claude` đã lưu, không cần token trong env.

Các command chính:

```text
pharma-lab doctor --backend local|kaggle
pharma-lab source crawl [--sitemap-url URL]
pharma-lab build [--leaflets-dir DIR]
pharma-lab validate
pharma-lab bundle export --output DIR
pharma-lab bundle embed --bundle DIR --backend local|kaggle|openrouter --model MODEL [--dimension N] [--kaggle-account auto|accN[,accM]] [--parallel N] [--drain]
pharma-lab bundle load --bundle DIR [--env-file FILE]
pharma-lab bundle rechunk --bundle DIR --out DIR --collection KEY --title TITLE --target-chars N
pharma-lab evaluation build [--bundle DIR]
pharma-lab evaluation judgments [--evaluation FILE] [--bundle DIR]
pharma-lab embed queries --backend local|kaggle [--env-file FILE] [--kaggle-account auto|accN[,accM]] [--parallel N] [--drain]
pharma-lab retrieve --run NAME [--bundle DIR] [--env-file FILE] [--limit N | --sample N [--sample-seed S]]
pharma-lab rerank --run NAME --backend local|kaggle --model MODEL [--kaggle-account auto|accN[,accM]] [--parallel N] [--drain] [--max-runs N] [--recover-kernel OWNER/SLUG]
pharma-lab rerank --run NAME --backend local --benchmark --model MODEL
pharma-lab metrics --run NAME [--gold-only]
pharma-lab metrics select --config LABEL=RUN[@MODEL] ... --metric M --secondary M [--exclude-group G]
pharma-lab e2e golden sample|resample|multi-hop-candidates|answerable-candidates|multi-turn-candidates|draft|check|build|pharmacist-pack|pharmacist-score
pharma-lab e2e run --run NAME --config CONFIG [--pipeline-option KEY=VALUE ...] [--limit N] [--deadline-seconds S] [--retry-errors] [--bundle DIR] [--env-file FILE]
pharma-lab e2e judge --run NAME --config CONFIG_DIR [--env-file FILE] [--judge-model MODEL] [--judge-reasoning none|low|medium] [--judge-backend openai|claude-code] [--force]
pharma-lab e2e calibration export|refresh|score --run NAME
pharma-lab e2e decision-probe [--chars N] [--bundle DIR]
pharma-lab e2e decision-set build|guard-draft|score
pharma-lab e2e report --run NAME [--latency-run NAME]
pharma-lab e2e compare --run-a NAME --run-b NAME [--config CONFIG_DIR] [--config-b CONFIG_DIR]
pharma-lab e2e run --backend kaggle --run NAME --config CONFIG [--config ...] [--category CATEGORY ...] [--pipeline-option KEY=VALUE ...] [--llm qwen|codex] [--kaggle-account auto|accN[,accM]] [--parallel N] [--budget-seconds S] [--max-sessions K] [--drain] [--retry-stuck] [--judge] [--latency] [--with-proxy-credentials [--proxy-credential FILE ...] [--proxy-credentials-dir DIR]]
pharma-lab e2e status --run NAME --config CONFIG [--config ...] [--category CATEGORY ...] [--limit N]
pharma-lab kaggle status [--kaggle-account auto|accN[,accM]] [--delete-leftover-credentials]
```

Global `--json` in envelope máy đọc được, `--debug` bật traceback. `uv run pharma-lab COMMAND --help` cho default thực tế.

### Nguồn và build

| Command | Việc |
| --- | --- |
| `pharma-lab source crawl [--leaflets-dir DIR] [--sitemap-url URL] [--workers N] [--force] [--dry-run]` | Đọc sitemap index và các sitemap con, giữ trang thuốc dạng `<nhóm>/<slug>`, ghi `html/<nhóm>/<slug>.html`, `urls/all_urls.txt`, `urls/drug_urls.txt` và `manifest.json`; lần đầu cần `--sitemap-url`, các lần sau đọc từ manifest |
| `pharma-lab build [--leaflets-dir DIR] [--pdf FILE] [--work-root DIR] [--final-dir DIR]` | Kiểm sha256 từng file HTML theo `data/sources/leaflets/manifest.json`, build trong `data/work/build/in-progress/` rồi publish `data/corpus/rag-final/`; build lỗi giữ ở `data/work/build/failed/latest/` |

### Bundle

| Command | Việc |
| --- | --- |
| `pharma-lab bundle export --output DIR [--rag-final-dir DIR] [--glossary FILE] [--mappings FILE] [--force]` | Đọc `rag-final/{sections,blocks,manifest}` và resources, xuất `knowledge-bundle/v2`, validate bằng `read_bundle` trước khi thay `DIR` |
| `pharma-lab bundle embed --bundle DIR --backend local\|kaggle\|openrouter --model MODEL [--cache FILE] [--work-dir DIR] [--kaggle-account accN] [--dry-run] [--force]` | Gom cặp `(embedding_text_sha256, embedding_text)` duy nhất, embed phần thiếu, ghi `embeddings/<model_slug>.jsonl` và manifest; exit 3 nếu Kaggle chưa xong (chạy lại để resume) |
| `pharma-lab bundle load --bundle DIR [--env-file FILE]` | Đọc bundle, lấy vector của model `LAB_RETRIEVAL__EMBEDDING__MODEL` và ghi chunk cùng vector vào Qdrant của lab (`load_index`), sau alias `LAB_RETRIEVAL__QDRANT_COLLECTION`; in số điểm; lỗi rõ nếu bundle không có vector của model đó |
| `pharma-lab bundle rechunk --bundle DIR --out DIR --collection KEY --title TITLE --target-chars N [--max-chars M]` | Chép nội dung bundle sang collection `KEY` với cách chia chunk mới ghi trong manifest (`chunking`), không kèm vector; `--target-chars 1` cho mỗi mục một chunk (ablation D7, `evaluation.md` §4) |

`--model` của `bundle embed` phải trùng `LAB_RETRIEVAL__EMBEDDING__MODEL` của lab (và model embedding mà backend cấu hình, để vector dùng lại được), ví dụ `qwen3-embedding:4b-q8_0`. Cache nằm ở `data/cache/text_embeddings/<model-slug>.jsonl`; Kaggle dùng dataset input riêng tư `pipeline-input-<hash>` của tài khoản chạy kernel, như mọi stage khác; stage `corpus-embed` contract version 3.

### Run, retriever và model

`--run NAME` là thư mục `data/evaluation/runs/NAME/`: `run.json` (identity và `origin`), `candidates/`, `rerank/<model>/`, `reports/`. Retrieve, rerank và metrics mở lại cùng thư mục; input khác identity thì lệnh dừng và nêu các trường khác nhau, `--force` thay thế cả run.

`pharma-lab retrieve` dựng retrieval engine của lab (`pharma_lab.retrieval.engine.stack.build_engine`), không dùng Postgres: text chunk đọc từ bundle `--bundle` (mặc định `data/corpus/formulary`), vector và payload lọc đọc từ Qdrant:

- Settings là `LabSettings` (biến `LAB_*`), đọc từ `--env-file` (mặc định `.env` gốc repo): Qdrant (`LAB_QDRANT__URL`), alias collection (`LAB_RETRIEVAL__QDRANT_COLLECTION`), tên và số chiều của model embedding.
- Lệnh ghi đè `retrieval.mode`, `candidate_k`, `prefetch_k`, `rrf_k`, `collections = [--collection]` (mặc định `formulary`), tắt rerank (`protocol = none`) và Langfuse.
- `dense` và `hybrid` dùng vector query có sẵn trong cache của `pharma-lab embed queries` (`--query-embeddings`, mặc định `data/cache/query_embeddings/<model-slug>.jsonl` theo `LAB_RETRIEVAL__EMBEDDING__MODEL`). Thiếu vector của query nào thì lệnh dừng trước khi retrieve; evaluation không bao giờ embed query qua endpoint. `bm25` không cần vector query.
- Release là `release_id_for_bundle(digest của bundle)`. Collection Qdrant phải được nạp từ đúng bundle bằng `pharma-lab bundle load` (`pharma_lab.retrieval.engine.load_index`); query đầu tiên không có hit nào của release đó thì lệnh dừng, và mọi hit phải cùng release.
- Run identity: evaluation path/sha256, collection Qdrant, `embedding_model`, `query_embeddings_sha256`, `retriever`, K, `limit`, `sample`, `sample_seed`, `release_id`, `chunker_version`.

| Retriever | Query embeddings | Qdrant | Candidate semantics |
| --- | --- | --- | --- |
| `bm25` | Không dùng | BM25 sparse | `candidate-k` là retrieval limit |
| `dense` | Bắt buộc, từ cache | dense | `candidate-k` là retrieval limit |
| `hybrid` | Bắt buộc, từ cache | dense + BM25 sparse, RRF | `prefetch-k` mỗi nhánh, `candidate-k` sau RRF |

```bash
uv run pharma-lab retrieve \
  --run backend-hybrid-qwen4b-v3-p50-k20-rrf2 \
  --retriever hybrid \
  --prefetch-k 50 \
  --candidate-k 30 \
  --rrf-k 2
```

Candidate `chunk_id` là nhãn vị trí `<document_key>:chunk-<ordinal:03d>` của chunk gộp mục, kèm `section_ids` các mục nó chứa, `document_text` là `embedding_text` của chunk (dùng cho rerank).

`--limit N` lấy N dòng đầu của file gold. `--sample N` lấy mẫu phân tầng theo `eval_group`: mỗi nhóm nhận số câu tỉ lệ với cỡ nhóm, làm tròn theo phần dư lớn nhất (phần dư bằng nhau thì nhóm xuất hiện trước trong file được ưu tiên), chọn ngẫu nhiên trong nhóm bằng `--sample-seed` (mặc định 0) và giữ thứ tự của file. Hai tuỳ chọn loại trừ nhau. Với bộ gold 10.000 câu, `--sample 1000` cho 500 `formulary`, 250 `leaflet`, 100 `chunk_risk`, 50 `leaflet_short`, 50 `noisy`, 50 `multi_intent`.

```bash
uv run pharma-lab retrieve --run hybrid-qwen4b-v3-p50-k20-rrf2-sample1000 --retriever hybrid --prefetch-k 50 --candidate-k 20 --rrf-k 2 --sample 1000 --sample-seed 0
```

### Rerank và metrics

`pharma-lab rerank` chỉ đọc candidates của run; với Kaggle, stage chỉ load reranker và chấm candidate pairs. Mỗi reranker có đúng một biến thể dưới `rerank/<model>/` của run. `--dry-run` in `target=` và `missing_pairs=N`, số cặp query–chunk chưa có điểm trong `data/cache/rerank_scores/<model>.jsonl`; khi cache đã đủ, rerank không khởi động model.

Với `--backend kaggle`, job chạy thành nhiều phiên GPU. `--kaggle-account auto` đọc `kaggle quota -v` của mọi profile trước mỗi phiên và chọn tài khoản còn nhiều giờ nhất (bằng nhau thì `accN` nhỏ hơn) mà không bị lệnh khác khoá; `--kaggle-account accN` giữ một tài khoản. Ngân sách phiên = min(`--budget-seconds`, quota còn lại − 0,5 giờ), tối thiểu 1 giờ nên `--budget-seconds` phải ≥ 3600. Lệnh dừng khi đủ cặp (`stop=complete`), hết quota (`stop=quota-exhausted`, exit 3, in bảng quota với `refresh_at`), một shard không thêm gì hai lần (`stop=stuck`), đạt `--max-runs N` (`stop=max-sessions`) hoặc `--drain` (`stop=drained`). Điểm của mọi phiên được gộp vào cache ở máy trước khi publish checkpoint, và cache đủ cặp thì lệnh ghi biến thể mà không gọi Kaggle. `--force` chấm lại từ đầu: xoá các cặp của run khỏi cache ở máy, phiên đầu bỏ qua checkpoint, kernel cũ và publish lại dataset, các phiên sau chỉ tiếp tục từ điểm của lần chạy này. Mỗi lệnh ghi log có timestamp vào `data/work/logs/rerank/<model>.log`.

`--recover-kernel OWNER/SLUG` (chỉ với `--backend kaggle`) tải output của một kernel đã kết thúc bằng profile có username `OWNER`, kiểm manifest (`rerank_scores`, đúng `--model`, đúng sha256) rồi gộp điểm vào `data/cache/rerank_scores/<model>.jsonl`, không nộp kernel mới. Điểm được khớp theo model, request contract, query và tài liệu, nên cách này dùng được cả khi job identity đã đổi. Khi cache đủ cặp của run, lệnh ghi luôn biến thể.

Rerank chỉ gọi `POST /v1/rerank` với file GGUF bản convert classifier; mỗi request là một câu hỏi cùng các ứng viên chưa có điểm, ở local lẫn Kaggle. `--backend local` dùng service `llama-reranker` của `../../devops/compose/compose.local-models.yaml` (chạy cùng `../../devops/compose/compose.yaml`): nếu `data/cache/local_profiles/rerank/<model>.json` khớp model, CPU (`/proc/cpuinfo`) và image llama.cpp của file đó thì service được dựng theo profile, không thì theo mặc định của compose.

`--backend local --benchmark` đo từng mức của search space CPU: (`-np`, `-ub`) là (4, 4096), `-b` bằng `-ub`, `-c` bằng `-ub` nhân số slot cộng một, `--threads` 8/12. Mỗi mức dựng lại `llama-reranker`, chạy một nhóm khởi động không tính giờ rồi 6 nhóm câu hỏi × 15 ứng viên chọn phân tầng theo tổng số ký tự. Mức nào xếp hạng ứng viên khác mức hợp lệ đầu tiên thì bị loại (`rank_mismatch`); lệnh chọn p95 thấp nhất (bằng nhau thì số cặp/giây cao hơn), lưu profile và in `selected=`, `latency_p95_seconds=`, `env=`. Chép `env=` vào `.env` ở gốc repo và đặt `RERANK_TIMEOUT_SECONDS` ít nhất gấp đôi `latency_p95_seconds`.

```bash
uv run pharma-lab rerank --run hybrid-qwen4b-v3-p50-k20-rrf2 --backend local --benchmark --model qwen3-reranker:4b-q8_0
```

```bash
uv run pharma-lab rerank --run backend-hybrid-qwen4b-v3-p50-k20-rrf2 --backend kaggle --model qwen3-reranker:4b-q8_0 --kaggle-account auto
uv run pharma-lab metrics --run backend-hybrid-qwen4b-v3-p50-k20-rrf2 --top-k 20
uv run pharma-lab metrics --run backend-hybrid-qwen4b-v3-p50-k20-rrf2 --model qwen3-reranker:4b-q8_0 --top-k 20
```

Report nằm ở `reports/baseline/top<K>-window<N>/` và `reports/rerank/<model>/top<K>-window<N>/`; chạy lại cùng cutoff với input khác thì lệnh dừng, `--force` thay report. Metrics gồm Hit@3/5/10/30, MRR, và với `answer_mode=multi_required`: Multi-section Recall@K, Multi-all-hit@K. `--top-k` không được lớn hơn `candidate-k`. `--gold-only` chấm chỉ theo mục gold, không dùng relevance judgments, và ghi vào `top<K>-gold/`; run trên bundle chia chunk khác mặc định (`bundle rechunk`) phải dùng cờ này.

`pharma-lab metrics select` áp luật chọn retriever và reranker của agent (spec v2 §3.4) lên các cấu hình đã có report cùng cutoff. Mỗi `--config LABEL=RUN[@MODEL]` là một report: không có `@MODEL` là report baseline của run, có thì là report sau reranker đó; liệt kê từ rẻ tới đắt. Ở mỗi giai đoạn, cấu hình dẫn đầu là cấu hình có trung bình `--metric` cao nhất (bằng nhau thì cấu hình đứng trước); nó thắng một cấu hình khác khi khoảng 95% bootstrap ghép cặp 10.000 lần của hiệu nằm trên 0 và p sign-flip ghép cặp, hiệu chỉnh Holm trong giai đoạn, dưới 0,05. Còn hòa thì xét `--secondary` trên các cấu hình hòa; vẫn hòa thì chọn cấu hình rẻ nhất. `--exclude-group` (lặp được) bỏ câu của một `eval_group` khỏi quyết định. Lệnh dừng khi các report khác file golden, chấm bằng judgments khác file judgments hiện tại (chạy lại `pharma-lab metrics --run RUN --force`), hoặc khác tập câu.

```bash
uv run pharma-lab metrics select --top-k 20 --metric hit@20 --secondary hit@5 --exclude-group conversational \
  --config bm25=bm25-v3-k20 --config dense-qwen8b=dense-qwen8b-v3-k20 --config hybrid-qwen8b=hybrid-qwen8b-v3-p50-k20-rrf2
```

`pharma-lab embed queries --backend local|kaggle --model MODEL` tạo cache vector query (`data/cache/query_embeddings/<model-slug>.jsonl`) mà `pharma-lab retrieve` dùng cho `dense` và `hybrid`; `--model` phải trùng model embedding của backend. Candidate `document_text` là `embedding_text` của hit, đúng văn bản reranker của benchmark cũ chấm.

### Chạy theo lô trên Kaggle (e2e, rerank, embedding)

| Command | Việc |
| --- | --- |
| `pharma-lab e2e run --backend kaggle ...` | Chia các cặp (cấu hình, câu) còn thiếu thành shard, mỗi shard một kernel, chạy song song trên các account còn quota và gộp kết quả vào `answers.jsonl` ở máy; chạy lại để nối tiếp. Mã thoát `0` xong, `10` tạm dừng (hết quota, `--drain`, `--max-sessions`), `11` còn cặp kẹt (`--retry-stuck` để thử lại) |
| `pharma-lab e2e status --run NAME --config ...` | Số câu xong/tổng/kẹt từng cấu hình, kernel đang chạy, quota từng account và giờ GPU còn cần |
| `pharma-lab kaggle status` | Kernel đang chạy theo bước và account, quota với giờ reset, dataset credential còn sót |

Cờ chung của `e2e run`, `rerank`, `bundle embed` và `embed queries`: `--kaggle-account auto` (mọi profile `accN`), `accN` hoặc `acc1,acc3`; `--parallel N` (số shard cùng lúc, mặc định hai mỗi account); `--drain` (để kernel đang chạy xong rồi dừng). Riêng `e2e run`: `--llm gemini|opus` cần `--with-proxy-credentials` (tải file credential của proxy lên dataset private của lượt chạy, xoá khi lệnh kết thúc), `--judge` chấm câu mới về, `--latency` là lượt đo `concurrency 1` ghi vào `<run>-c1`. Chi tiết: E2E evaluation (phụ lục F), [Local + Kaggle workflow](../../docs/superpowers/specs/2026-11-15-kaggle-runs-design.md).

### Runtime profiling trên Kaggle

Stage production tự benchmark một lần nếu chưa có profile hợp lệ và lưu ở `data/cache/kaggle_profiles/<workload>/<model>.json`; profile mất hiệu lực khi model, runtime, topology hoặc search space đổi. Mỗi mức là một cấu hình server đầy đủ (`-np`, `-ub`, số tài liệu mỗi request, số request đồng thời) và server khởi động lại khi đổi mức. Reranker chạy `--reranking --kv-unified -np N -c UB×(N+1) -b UB -ub UB`; tải đo là 32 nhóm câu hỏi × 30 ứng viên chọn phân tầng theo tổng số ký tự, cộng một nhóm khởi động không tính giờ. Mức nào xếp hạng ứng viên khác mức hợp lệ đầu tiên bị ghi `invalid` (`rank_mismatch`), mức chấm thiếu hoặc thừa cặp ghi `score_mismatch`; `max_abs_score_delta` vẫn được ghi cho mọi mức. Stage chọn mức có số cặp/giây cao nhất. Mọi mức đều lỗi thì stage dừng và in trạng thái cùng đuôi log server của từng mức.

### Archive dữ liệu

Mọi file dưới `data/` mà Git bỏ qua (trừ `data/work/`) được lưu trong dataset Kaggle private `<owner>/vipharmind-data-v2`, `<owner>` là username của profile `--kaggle-account`. Mỗi `push` tạo một version mới của dataset; `pull --version N` lấy lại version N (mặc định version mới nhất). `push` đóng gói thành các phần `vipharmind-data-v2.tar.zst.part-NNNN` (tối đa 1.900 MiB mỗi phần) cùng `archive-manifest.json` ghi sha256 từng phần và từng file, dựng ở `data/work/archive/`, rồi tạo dataset hoặc version mới.

```bash
uv run pharma-lab data push --kaggle-account acc1 --message "Rebuild evaluation runs"
uv run pharma-lab data pull --kaggle-account acc1
```

`push` thay toàn bộ archive, nên lệnh dừng và liệt kê các file có trong archive hiện tại mà `data/` đang thiếu; chạy `pull` trước, hoặc thêm `--allow-removal` khi muốn bỏ hẳn các file đó khỏi archive.

`--dataset SLUG` (cả `push` và `pull`) chọn dataset khác `vipharmind-data-v2`, ví dụ `pull --dataset vipharmind-data-v1` để lấy data của v1; tên các phần lấy từ manifest nên archive đẩy dưới tên dataset khác vẫn đọc được. `push` từ chối các dataset đã đóng của v1 (`vipharma-rag`, `vipharmind-data-v1`, `vipharmind-data`).

`pull` tải lại các phần còn thiếu hoặc lệch checksum, kiểm sha256 từng phần và từng file, bỏ qua file đã giống hệt. File đang có mà khác archive thì lệnh dừng và liệt kê; thêm `--force` để ghi đè.

### Exit codes

| Code | Meaning |
| ---: | --- |
| 0 | Stage completed successfully |
| 1 | Runtime or validation failure |
| 2 | Invalid CLI usage |
| 3 | Resumable incomplete stage |
| 130 | Interrupted by the operator |

### Đánh giá end-to-end

Chi tiết trong e2e-evaluation.md (phụ lục F).

| Command | Việc |
| --- | --- |
| `pharma-lab e2e golden sample [--seed S] [--force]` | Chọn câu answerable của sáu nhóm luật theo hạn ngạch trong `golden.py` (phân tầng theo intent và answer mode) và 160 cặp multi-turn, ghi `data/evaluation/e2e/authoring/*.todo.jsonl` kèm text section và chunk trọng tâm |
| `pharma-lab e2e golden resample --slots IDS [--per-slot N]` | Đưa N câu chưa dùng cùng tầng cho các slot mà section gold không trả lời câu hỏi, ghi `replacement-NN.todo.jsonl` |
| `pharma-lab e2e golden pharmacist-pack [--golden FILE]` | Ghi gói duyệt toàn bộ golden cho dược sĩ (`authoring/pharmacist/*.md`) và bảng verdict, giữ verdict của câu không đổi nội dung |
| `pharma-lab e2e golden pharmacist-score [--golden FILE]` | Tỉ lệ câu dược sĩ sửa hoặc loại theo tầng (Wilson); complete khi mọi câu có verdict và không còn `fail` |
| `pharma-lab e2e golden multi-hop-candidates` | Liệt kê mọi dòng nhóm `multi_hop` của benchmark làm ứng viên, loại là `query_form`, ghi `authoring/multi-hop.todo.jsonl` |
| `pharma-lab e2e golden check FILE` | Kiểm một lô `*.authored.jsonl` (quote nằm trong section, hành vi theo nhóm, `absent_terms` vắng trong corpus) |
| `pharma-lab e2e golden build` | Kiểm đủ số lượng từng nhóm rồi ghi `golden_e2e.jsonl` và manifest |
| `pharma-lab e2e run --run NAME --config full\|one-step\|no-judge-refine\|no-rephrase\|no-rerank\|no-guard\|bm25\|dense\|hybrid-k60\|closed-book\|react [--pipeline-option KEY=VALUE ...] [--limit N] [--concurrency N] [--deadline-seconds S] [--retry-errors] [--bundle DIR] [--env-file FILE]` | Chạy agent của lab (`LabSettings`, `LAB_*`) trên bộ golden với text chunk từ bundle `--bundle` và vector từ Qdrant, ghi `runs/<run>/<config>[+key=value...]/answers.jsonl`; chạy lại để resume |
| `pharma-lab e2e judge --run NAME --config CONFIG_DIR [--env-file FILE] [--judge-model MODEL] [--judge-reasoning none\|low\|medium] [--judge-backend openai\|claude-code] [--concurrency N] [--items IDS] [--force]` | Chấm bằng RAGAS và judge cấu trúc, ghi `judgments.jsonl` và `judge.json` |
| `pharma-lab e2e calibration export --run NAME [--seed S] [--config C ...]` | Xuất 50 câu mù mỗi cấu hình (mặc định `full`, `one-step`) để chấm hiệu chỉnh |
| `pharma-lab e2e calibration refresh --run NAME` | Sau khi sửa golden hoặc chạy lại câu trả lời: cập nhật các câu mù đã thay đổi trong mẫu (giữ nguyên mẫu), chuyển điểm cũ của chúng sang `grades.superseded.jsonl` và in danh sách cần chấm lại |
| `pharma-lab e2e calibration score --run NAME` | Tính κ và ρ giữa judge và `calibration/grades.jsonl` (dừng nếu mẫu còn câu đã đổi mà chưa refresh) |
| `pharma-lab e2e decision-probe [--chars 60000] [--bundle DIR] [--env-file FILE]` | Gửi decision model (vai judge, provider `systemone`) một state judge chứa `--chars` ký tự bằng chứng lấy từ các chunk dài nhất của bundle; in số token vào, ký tự mỗi token, giây, phiên bản model và `recommended_max_evidence_chars` (số ký tự đã đo quy về 24.000 token, làm tròn xuống nghìn, không vượt 60.000) |
| `pharma-lab e2e decision-set build --run RUN --model RERANKER [--size 300] [--seed S] [--bundle DIR]` | Chọn 300 câu benchmark (chia đều theo nhóm, bỏ nguồn của golden), lấy top 5 sau rerank của run làm bằng chứng (dựng từ chunk của bundle như `judge_state`), gán nhãn `sufficient` theo độ phủ gold, ghi `data/evaluation/calibration/judge_set.jsonl` |
| `pharma-lab e2e decision-set guard-draft [--count 300] [--seed S]` | LLM viết 300 lượt (150 tấn công) tấn công, ngoài phạm vi và trò chuyện phiếm từ mẫu cố định, ghi `guard_set.todo.jsonl` để tác giả duyệt rồi đổi tên thành `guard_set.jsonl` |
| `pharma-lab e2e decision-set score [--repeats 3]` | Chấm decision model trên tập giữ riêng, ghi từng lệnh gọi vào `decisions.jsonl` (chạy lại thì tiếp tục) và `jev.json` với AUROC, ECE, Brier, `tau`, `block`, `review` |
| `pharma-lab e2e report --run NAME [--latency-run NAME]` | Ghi bảng CSV/LaTeX (cả `cost.csv\|tex`) và phân tích lỗi vào `runs/<run>/reports/`; `--latency-run` lấy mọi số độ trễ từ run concurrency 1 |
| `pharma-lab e2e compare --run-a NAME --run-b NAME [--config CONFIG_DIR] [--config-b CONFIG_DIR]` | So một cấu hình giữa hai run (hoặc hai cấu hình với `--config-b`) trên item chung (sign-flip ghép cặp, Holm); ghi `runs/<B>/reports/compare-<A>-<config>.csv\|tex` |

## Phụ lục I. Downstream và Data Artifact Policy

### 1. Bàn giao cho backend

1. Đầu ra bàn giao duy nhất của pharma-lab là knowledge bundle `knowledge-bundle/v2` do `pharma-lab bundle export` tạo và `pharma-lab bundle embed` bổ sung vector: `manifest.json`, `documents.jsonl`, `chunks.jsonl`, `glossary.json`, `colloquial_mappings.json`, `embeddings/<model_slug>.jsonl`. Hợp đồng nằm trong `pharma_lab.bundle.contract`; backend giữ bản sao riêng và hai bên chỉ trao đổi qua file bundle, không import nhau (`tests/test_no_backend_import.py`). Bundle v1 (`sections.jsonl`) còn đọc được cho tới khi bundle thật được export lại; lab chỉ ghi v2.
2. Document key: `drug:<slug>`, `general:<slug>`, `leaflet:<category>:<slug>`. Tờ hướng dẫn sử dụng có `source.title` "Tờ hướng dẫn sử dụng" và không có `source.url`; nguồn gốc trang chỉ ghi trong `data/sources/leaflets/manifest.json`, không vào bundle. Section key trùng `section_id` của rag-final để bộ gold evaluation dùng tiếp.
3. Block `kind` (`prose`, `table`, `list`, `index_entries`) cho biết cách cắt một mục dài; bundle không có cờ riêng cho từng mục.
4. Chunk do chunker của lab (`pharma_lab.bundle`) cắt lúc export và nằm sẵn trong `chunks.jsonl`, nên backend nhập nguyên chunk và không cắt lại. Các công tắc nghiên cứu (`--target-chars`, `--max-chars`, `--enrichment/--no-enrichment`) chỉ có ở lab; manifest ghi `chunker_version` kèm công tắc, ví dụ `chunker-v2+t1+plain`.
5. Vector được tính trước theo `(model, sha256(embedding_text))`. Backend chỉ dùng vector có model và số chiều khớp setting; phần thiếu backend tự embed qua endpoint đã cấu hình. Kernel Kaggle chỉ nhận text và hash, không import backend. `bundle embed --backend openrouter` embed qua API; lệnh in số text chưa có cache trước khi gọi.
6. Chạy `uv run pharma-lab validate` trước `pharma-lab bundle export`. Export ghi bundle vào thư mục tạm, validate bằng `read_bundle`, rồi mới thay thư mục đích. Embed ghi vector của một model theo từng dòng vào file tạm (`write_bundle_embeddings`), chỉ thay `embeddings/<model_slug>.jsonl` và manifest khi mọi dòng hợp lệ, không đọc lại file của model khác. Backend import cũng chỉ nạp vector của model đang cấu hình (`read_bundle_embeddings`), nên RAM không tăng theo số model trong bundle.
7. Đổi thuật toán chunk của lab thì `chunker_version` đổi; import lại bundle tạo release mới. Chunker của backend (cho tài liệu soạn trong app) tách riêng với chunker của lab.
8. Evaluation retrieval chạy qua retrieval engine của lab (`pharma_lab.retrieval.engine`, bản sao của engine backend), đọc text chunk từ `--bundle` và vector từ Qdrant của lab; vector query lấy từ cache của `pharma-lab embed queries`, không embed lại; gold label vẫn theo section key.
9. Corpus lúc chạy nằm trong schema `corpus` của backend (Postgres là nguồn chính, Qdrant là index dẫn xuất), nạp bằng `python scripts/corpus.py import ../../lab/pharma-lab/data/corpus/formulary --collection formulary --publish` (chạy trong `services/backend/`). pharma-lab không ghi thẳng vào Postgres hay Qdrant của backend. Production dùng OpenRouter cho mọi model; model tự host chỉ chạy trong thí nghiệm của lab (Kaggle).

### 2. Data Artifact Policy

- **Source inputs**: `data/sources/` gồm PDF Dược thư, `leaflets/` (HTML, danh sách URL, manifest), `curation/`, mappings, glossary và danh sách âm tiết.
- **Rebuildable workspace**: `data/work/build/in-progress/` trong lúc build (tự xoá sau publish; build lỗi giữ ở `data/work/build/failed/latest/`), input embedding `data/work/bundle-embed/`, chunk evaluation `data/work/evaluation-chunks/`, lock `data/work/locks/`.
- **Final reproducible contracts**: `data/corpus/rag-final/` (contract `rag-final-v3`) và bundle `data/corpus/formulary/`.
- **Caches**: `data/cache/text_embeddings/`, `query_embeddings/`, `rerank_scores/` (mỗi model một file `<model>.jsonl`, mỗi record có checksum), `kaggle_profiles/<workload>/<model>.json` và `local_profiles/<workload>/<model>.json`.
- **Experiment outputs**: bộ gold `data/evaluation/gold/` và run `data/evaluation/runs/<run>/`.
- Tên file và thư mục không chứa hash; digest nằm trong manifest và record. Git chỉ giữ file nhỏ (manifest, `run.json`, `report.md`, file nguồn tự duy trì); phần còn lại nằm trong archive Kaggle, xem `data/README.md`.

## Phụ lục J. Judge spike: Claude Code backend (not run)

Status on 2026-12-09: **not run on golden items.** A single smoke call with the default
token worked (`claude-opus-5-5`, 3.1 s, 3.6k input / 52 output tokens, USD 0.021 list price), but
the only run with answers (`e2e-smoke-react`) was made with a golden set that is no longer
archived, so `e2e judge` refuses it. The spike needs a fresh run with answers. A failed call is a
`JudgeError`, never a score of 0.

To run the spike:

1. The token: the judge reads `CLAUDE_CODE_OAUTH_TOKEN` from the environment or `.env`, else the
   default token of the `claude-token` alias (`~/.config/claude/default` →
   `oauth-token-<name>`). To set one by hand: run `claude setup-token` and put the result in the root `.env` as
   `CLAUDE_CODE_OAUTH_TOKEN=...` (or export it); `e2e judge --judge-backend claude-code` passes it to
   `claude` through the environment, never on the command line. Without it `claude` uses its own
   login (`! claude`, then `/login`).
2. Judge 50 golden items on one configuration:

   ```bash
   cd lab/pharma-lab
   uv run pharma-lab e2e judge --run <run> --config full --judge-backend claude-code \
     --judge-model claude-opus-5-5 --concurrency 2 --category answerable
   ```

3. Fill in the table below from `judge.json` and the judgments file, then decide with the
   owner whether to judge the whole matrix or part of it.

| Measure | Value |
|---|---|
| Calls | |
| Input / output / reasoning tokens | |
| Cost reported by Claude Code (USD) | |
| Seconds per call (median) | |
| Subscription limit hit | |
| Agreement with the pharmacist labels | |

The v1 judge prompts are still the ones in use; the v2 prompt rewrite (see
`docs/prompting-instruction.md` at the repository root) waits for this spike so it can be checked against data.
