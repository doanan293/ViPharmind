# experiments

Mỗi ý tưởng một thư mục, đặt tên theo ngày và chủ đề, ví dụ `2026-12-jev-gate/`. Đây là chỗ thử nhanh; lab vẫn chạy bình thường và đây không phải package.

Luật:

- `experiments/` import được mọi thứ trong `pharma_lab`; không code nào trong `src/` hay `tests/` import nó (`tests/test_layout.py::test_nothing_imports_experiments`).
- Không import `pharma_agent` (`tests/test_no_backend_import.py` quét cả thư mục này).
- Ruff dùng bộ rule chung của repo (`../../ruff.toml`, không có rule docstring hay độ phức tạp), không ngoại lệ riêng; pyrefly loại thư mục này (`project-excludes`).
- Không bắt buộc test. Số nào vào paper thì phải có `run.json` (run identity) để dựng lại được.
- Không commit dữ liệu lớn, khoá hay file `.env`.

Lên chính thức: thí nghiệm thành luồng chạy lặp lại hoặc có số trong paper thì chuyển vào package tương ứng dưới `src/pharma_lab/` (`retrieval/`, `agents/`, `e2e/`, ...) kèm test cho phần tính số. Giải pháp thắng hẳn thì backend viết lại theo chuẩn repo `docs/engineering-guide.md`; không copy file từ đây sang backend.
