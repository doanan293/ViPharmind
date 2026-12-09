# Downstream và Data Artifact Policy

## 1. Bàn giao cho backend

1. Đầu ra bàn giao duy nhất của pharma-lab là knowledge bundle `knowledge-bundle/v2` do `pharma-lab bundle export` tạo và `pharma-lab bundle embed` bổ sung vector: `manifest.json`, `documents.jsonl`, `chunks.jsonl`, `glossary.json`, `colloquial_mappings.json`, `embeddings/<model_slug>.jsonl`. Hợp đồng nằm trong `pharma_lab.bundle.contract`; backend giữ bản sao riêng và hai bên chỉ trao đổi qua file bundle, không import nhau (`tests/test_no_backend_import.py`). Bundle v1 (`sections.jsonl`) còn đọc được cho tới khi bundle thật được export lại; lab chỉ ghi v2.
2. Document key: `drug:<slug>`, `general:<slug>`, `leaflet:<category>:<slug>`. Tờ hướng dẫn sử dụng có `source.title` "Tờ hướng dẫn sử dụng" và không có `source.url`; nguồn gốc trang chỉ ghi trong `data/sources/leaflets/manifest.json`, không vào bundle. Section key trùng `section_id` của rag-final để bộ gold evaluation dùng tiếp.
3. Block `kind` (`prose`, `table`, `list`, `index_entries`) cho biết cách cắt một mục dài; bundle không có cờ riêng cho từng mục.
4. Chunk do chunker của lab (`pharma_lab.bundle`) cắt lúc export và nằm sẵn trong `chunks.jsonl`, nên backend nhập nguyên chunk và không cắt lại. Các công tắc nghiên cứu (`--target-chars`, `--max-chars`, `--enrichment/--no-enrichment`) chỉ có ở lab; manifest ghi `chunker_version` kèm công tắc, ví dụ `chunker-v2+t1+plain`.
5. Vector được tính trước theo `(model, sha256(embedding_text))`. Backend chỉ dùng vector có model và số chiều khớp setting; phần thiếu backend tự embed qua endpoint đã cấu hình. Kernel Kaggle chỉ nhận text và hash, không import backend. `bundle embed --backend openrouter` embed qua API; lệnh in số text chưa có cache trước khi gọi.
6. Chạy `uv run pharma-lab validate` trước `pharma-lab bundle export`. Export ghi bundle vào thư mục tạm, validate bằng `read_bundle`, rồi mới thay thư mục đích. Embed ghi vector của một model theo từng dòng vào file tạm (`write_bundle_embeddings`), chỉ thay `embeddings/<model_slug>.jsonl` và manifest khi mọi dòng hợp lệ, không đọc lại file của model khác. Backend import cũng chỉ nạp vector của model đang cấu hình (`read_bundle_embeddings`), nên RAM không tăng theo số model trong bundle.
7. Đổi thuật toán chunk của lab thì `chunker_version` đổi; import lại bundle tạo release mới. Chunker của backend (cho tài liệu soạn trong app) tách riêng với chunker của lab.
8. Evaluation retrieval chạy qua retrieval engine của lab (`pharma_lab.retrieval.engine`, bản sao của engine backend), đọc text chunk từ `--bundle` và vector từ Qdrant của lab; vector query lấy từ cache của `pharma-lab embed queries`, không embed lại; gold label vẫn theo section key.
9. Corpus lúc chạy nằm trong schema `corpus` của backend (Postgres là nguồn chính, Qdrant là index dẫn xuất), nạp bằng `python scripts/corpus.py import ../../lab/pharma-lab/data/corpus/formulary --collection formulary --publish` (chạy trong `services/backend/`). pharma-lab không ghi thẳng vào Postgres hay Qdrant của backend. Production dùng OpenRouter cho mọi model; model tự host chỉ chạy trong thí nghiệm của lab (Kaggle).

## 2. Data Artifact Policy

- **Source inputs**: `data/sources/` gồm PDF Dược thư, `leaflets/` (HTML, danh sách URL, manifest), `curation/`, mappings, glossary và danh sách âm tiết.
- **Rebuildable workspace**: `data/work/build/in-progress/` trong lúc build (tự xoá sau publish; build lỗi giữ ở `data/work/build/failed/latest/`), input embedding `data/work/bundle-embed/`, chunk evaluation `data/work/evaluation-chunks/`, lock `data/work/locks/`.
- **Final reproducible contracts**: `data/corpus/rag-final/` (contract `rag-final-v3`) và bundle `data/corpus/formulary/`.
- **Caches**: `data/cache/text_embeddings/`, `query_embeddings/`, `rerank_scores/` (mỗi model một file `<model>.jsonl`, mỗi record có checksum), `kaggle_profiles/<workload>/<model>.json` và `local_profiles/<workload>/<model>.json`.
- **Experiment outputs**: bộ gold `data/evaluation/gold/` và run `data/evaluation/runs/<run>/`.
- Tên file và thư mục không chứa hash; digest nằm trong manifest và record. Git chỉ giữ file nhỏ (manifest, `run.json`, `report.md`, file nguồn tự duy trì); phần còn lại nằm trong archive Kaggle, xem `data/README.md`.
