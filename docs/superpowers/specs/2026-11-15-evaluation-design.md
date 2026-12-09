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
`pharma-lab/docs/guides/{evaluation,e2e-evaluation,e2e-golden-authoring}.md`.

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

## 4. Ngoài phạm vi

- Ma trận thí nghiệm của bài mở rộng (A, B, C, D6 e2e, E1–E5, H), ngân sách quota và các run A1, A2
  (Task 11 của plan pha 0): spec `soict-paper`.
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
| 2026-09-22 | Rà soát golden v1, sửa 57 item theo tiêu chí cố định | Bản golden v1 đầu | Câu không nêu đối tượng, slug lọt vào câu hỏi, ý chính ngoài đoạn trích | `9732e8e:pharma-lab/docs/guides/e2e-evaluation.md` (mục 2) |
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

- `2026-11-15-soict-paper-design.md`: paper v1, v2, camera-ready; ma trận thí nghiệm dùng các bộ dữ liệu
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
