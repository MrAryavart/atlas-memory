# LoCoMo: where the score comes from and what moves it

Baseline run: **61.2%** accuracy, k=10, hybrid recall, `deepseek-flash` answer and judge, turns
stored as atoms without LLM extraction ([docs/BENCHMARK-LOCOMO.md](BENCHMARK-LOCOMO.md)).

## Two ceilings

Accuracy is retrieval multiplied by answering. Measured on the same corpus:

| measurement | value |
|---|---|
| gold evidence in top-10 (1,536 answerable questions) | 67.7% |
| gold evidence in top-20 | 78.6% |
| gold evidence in top-50 | 88.1% |
| all evidence retrieved, @10 (questions with ≥2 evidence turns, n=409) | 18.8% |
| all evidence retrieved, @50 | 42.0% |
| accuracy when the evidence was retrieved (k=20 run) | 73.3% |
| accuracy when the evidence was not (k=20 run) | 38.5% |

The k=20 run's 64.6% decomposes as 75.5% hit × 73.3% + 24.5% miss × 38.5%. Both halves have room:
the retriever misses a quarter of the evidence, and the answer model loses roughly a quarter of
the questions it has the evidence for.

## Levers measured

| lever | result | cost | verdict |
|---|---|---|---|
| k=20 instead of k=10 | **64.6% accuracy (+3.4 points)**, token F1 0.454 → 0.508, evidence hit 67.7% → 75.5% | prompt roughly doubles in tokens | ship |
| cross-encoder rerank over the top-20 (jina-reranker-v1-turbo-en), 3 conversations / 383 questions | evidence@1 **32.6% → 42.0% (+9.4)**, @5 60.3% → 66.3%, @10 72.9% → 75.7% (+2.9) | 0.5–1.5 s per query on CPU | implement as opt-in |
| rerank with `BAAI/bge-reranker-v2-m3-int8` over 50 candidates | ~1.7 s per query on this CPU; 2 of 10 conversations in 35 minutes | too slow at k=50 | only with a GPU or fewer candidates |
| stronger answer model (`deepseek-v4-pro`, thinking on), same k=10, 3 conversations | **59.4% vs 64.8%** baseline — worse | higher | not the lever |
| answer-prompt variants (convert relative times to dates, copy the exact words), same k=10, 3 conversations | plain **64.8%** · with citation suffix 65.8% · without citation 63.4% | one prompt | no clear win — plain stays |
| refuse-unless-quoted prompt (`--answer-prompt quote`), same k=10, 3 conversations | **55.5%** vs 64.8% plain; temporal 66.7% → 18.9%, adversarial 89.3% → 91.1% | one prompt | rejected — over-refuses |
| query expansion: question + 3 LLM rewrites fused by RRF, 383 questions | recall@10 **72.85% vs 72.85%** (no change); @20 81.98 vs 81.46; @1 31.85 vs 32.64 | one cheap LLM call + 4 searches | no gain |
| extraction on vs raw turns, 1 conversation (150 questions, k=10) | evidence found **72.7% raw turns vs 2.0% through the extractor**; 419 turns → 76 atoms | LLM extraction | extraction (built for durable user facts) drops QA-style detail |
| rerank end-to-end, k=20, top-50 candidates (`jina-reranker-v1-turbo-en`), 1 conversation (199 questions) | accuracy **65.3% vs 66.3%** baseline; evidence in the returned 20 **76.1% vs 82.7%** | ~2 s per query on CPU | keep opt-in, do not default |

The reranker is a precision instrument, not a recall win: it lifts rank 1 (evidence@1 32.6% → 42.0%
on the 3-conversation subset) but demotes some evidence that RRF had ranked 11–20, which is why at
k=20 the returned set got worse. It is implemented as `ATLAS_RERANK_MODEL=<model>` (off by default)
plus `search(..., rerank=True)`; atoms carry `rerank_score`. Use it where only the top hit is shown
(one-memory surfaces, the thought gate), not as a default for question answering.

The prompt experiments are within noise on 497 questions (±2 points), and the citation suffix that
helped accuracy slightly collapses token F1 (0.497 → 0.325), so the plain prompt stays.

Query expansion and the extraction stage were then measured (rows above): neither lifts the score.
That leaves two structural levers untested — a reflect-style multi-step answer path (retrieve →
read → re-query → answer, which is what Hindsight runs on this benchmark; see
[HINDSIGHT.md](HINDSIGHT.md)) and graph-aware retrieval that folds `edges` into ranking. The
extraction result also says ATLAS should keep verbatim turns retrievable alongside extracted atoms
(`atlas_observe` does this) rather than relying on the extractor alone.

## What to do, in order

1. **Default recall depth for question answering: k=20.** Measured +3.4 points, no code change
   beyond the caller asking for more.
2. **Optional local reranker.** Put a cross-encoder behind a flag; measured +9.4 at rank 1 and
   +2.9 at rank 10; rerun the end-to-end QA to confirm the accuracy gain before making it default.
3. **Multi-evidence retrieval for multi-hop.** All evidence in the top-10 is 18.8%, and category 1
   accuracy is 41.8% even at k=20. A second retrieval pass seeded by the first result (or a walk
   over `edges` after a relink) is the structural fix.
4. **Answer stage.** With the evidence in hand, 26.7% of answers are still wrong. Test a prompt
   that forces an explicit quote with its atom id, explicit date arithmetic, and a refusal only
   when no quote supports an answer.
5. **Memory construction.** Store atomic claims with entity links (the extraction pipeline) instead
   of raw turns; measure whether it lifts multi-hop.
6. **Evaluation hygiene.** Cross-family judge check on every run (done for the baseline: 92.5%
   agreement), then LongMemEval and `sdebench`.

## Reproduce the diagnostics

```bash
# evidence-rank curve, no LLM calls, ~4 minutes
python scripts/atlas-locomo-curve.py --data locomo10.json --out reports/locomo-evidence-curve.json
# same curve with a local cross-encoder reranking the top-20
python scripts/atlas-locomo-curve.py --data locomo10.json --rerank-model jinaai/jina-reranker-v1-turbo-en \
    --rerank-top 20 --out reports/locomo-evidence-curve-rerank.json
# end-to-end QA at k=20 (9–14 minutes, LLM calls)
DEEPSEEK_API_KEY=... python scripts/atlas-locomo.py --data locomo10.json \
    --out reports/locomo-k20.json --k 20 --workers 8
```

Per-question results for both QA runs are in `reports/locomo-k10.json` and `reports/locomo-k20.json`.
