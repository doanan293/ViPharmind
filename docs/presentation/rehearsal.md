# Tập dượt: SoICT 2026, paper 1360 (15 phút gồm Q&A)

Mục tiêu: nói khoảng 10:30, để lại khoảng 4:30 cho Q&A. Speaker notes tiếng Anh nằm trong file PPTX, phần chính tổng khoảng 1.370 từ, tương đương khoảng 10 phút rưỡi nếu nói khoảng 130 từ/phút.

| # | Slide | Thời lượng | Mốc cộng dồn |
|---|---|---|---|
| 1 | Title | 0:15 | 0:15 |
| 2 | Outline (lướt qua, một câu) | 0:05 | 0:20 |
| 3 | A real question, a real risk (Metformin khi cho con bú: Gemini closed-book "an toàn" ✗ / agent ✓) | 0:55 | 1:15 |
| 4 | Contributions | 0:35 | 1:50 |
| 5 | Corpus (Dược thư + tờ HDSD) | 0:35 | 2:25 |
| 6 | Search the way patients talk (Panadol đỏ, chữ Y, chữ P, TKTW) | 0:55 | 3:20 |
| 7 | Two evaluation sets | 0:40 | 4:00 |
| 8 | Pipeline | 1:05 | 5:05 |
| 9 | Retrieval: bảng 14 phương pháp, 97,5% / 99,2% | 0:45 | 5:50 |
| 10 | Each component earns its place: self-host embedder · k = 2 · reranker 4B; BM25 ×2,2, reranker ×1,4 | 1:00 | 6:50 |
| 11 | Grounding 18× / 25× | 0:45 | 7:35 |
| 12 | Một model mở 9B chạy mọi bước (so sánh từng metric với Gemini) | 0:40 | 8:15 |
| 13 | Each step is strong on its target questions (các bước bổ sung cho nhau) | 0:50 | 9:05 |
| 14 | What the extra LLM calls buy (Concat RAG, vòng judge–refine 295/185) | 0:45 | 9:50 |
| 15 | Takeaways | 0:35 | 10:25 |
| 16 | Thank you · Questions? (để slide này trên màn hình suốt Q&A) | 0:05 | 10:30 |

Nếu bị cắt giờ: slide 12 chỉ nói một câu, slide 10 bỏ hai bullet BM25 ×2,2 và reranker ×1,4.

## Slide backup để mở khi Q&A

- **18**: limitations đầy đủ (template questions, một dược sĩ, Wilson interval [0.722, 1.000]).
- **19**: bảng retrieval đầy đủ, có thêm Hit@3, MRR@30, CER@10.
- **20**: bảng end-to-end đầy đủ (Table 3).
- **21**: ablation, paired change (Table 4).
- **22**: nugget recall theo loại câu hỏi (Fig. 3).
- **23**: lát cắt retrieval và định nghĩa metric.
- **24**: judge có đáng tin không (κ, AC1, ρ so với dược sĩ; PPI) và 96,5% câu có trích dẫn được nguồn hỗ trợ. Mở khi bị hỏi về độ tin cậy của đánh giá tự động.
- **25**: citation recall bị mất ở đâu.
- **26**: transcript mẫu (follow-up, unanswerable, injection).

## Trước buổi trình bày

- Máy trình chiếu phải có font **Poppins** và **IBM Plex Mono**, có trong `docs/presentation/fonts/` (chỉ lưu trên máy, không đưa lên git). Không có font thì PowerPoint sẽ thay font khác và chữ có thể bị lệch.
- Nếu máy không cài được font, dùng `SoICT2026_ViPharmInd_talk_backup.pdf`. Bản PDF render đúng thiết kế nhưng không có speaker notes.
