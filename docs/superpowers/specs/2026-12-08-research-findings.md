# Research findings (condensed)

Condenses the research notes of 2026-10-14 … 2026-10-26 that code, specs and the paper still
rely on. Per-source walkthroughs (DeepSeek harness, Codex loop, per-paper literature entries)
and the v1 repository map are not kept; they stay in git history (`git log --stat -- docs/research`).
Verification marks as in the notes: VERIFIED / PARTIAL / UNVERIFIED; [V] vendor, [I] independent,
[D] derived.

## 1. Conclusions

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

## 2. Decision model (TypeSafe Jev)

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

## 3. Fair ReAct baseline

DeepSeek Harness (dsh), OpenAI Codex (`codex-rs/core`) and the Claude Agent SDK all stop when
the response has no tool call; Codex and dsh have no step limit. Our baseline adds: a limit of
6 tool rounds with a forced final answer when exhausted, duplicate-call blocking, tool results
truncated by head and tail, and the same evidence level and answer format as the pipeline, so
only the control loop differs.

## 4. Dataset review (2026-10-14, applied 2026-10-15)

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

## 5. Phase D results (retrieval, 2026-10-26)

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

## 6. Sources

Ferrazzi et al. 2026 (ACL Industry); Kumar et al. 2026; TASR 2026; HALT 2026; Tiny-Critic RAG;
REFLEX; Deußer, Sparrenberg, Sifa, arXiv 2609.37647 (independent Jev benchmark); Rewrite-Retrieve-
Read; CHIQ; Fensore 2025; TypeSafe documentation (docs.typesafe.ai: models, concepts/system-one,
model-jaggedness/jev-1.13, cookbooks) and evals.typesafe.ai. Full citation list with the six
literature threads: git history of `docs/research` (note 05).
