# LoCoMo: where the score comes from and what moves it

Headline run: **79.3%** overall accuracy (1,986 questions, k=20 turns + 10 gist atoms, per-session
gist atoms beside the verbatim turns, `cot3` answer format, 2-round IRCoT loop, `deepseek-flash`
answer and judge). On the 1,540 non-adversarial questions that vendors report, that is **75.5%**.
Earlier: 77.8% / 73.6% (`cot2` + gists), 68.3% (k=20 with the evidence-then-answer prompt), 64.6%
(k=20 plain) and 61.2% (k=10) — [docs/BENCHMARK-LOCOMO.md](BENCHMARK-LOCOMO.md). The 497-question
head-to-head set has its own ladder: 73.6% → 74.9% (`cot2`) → 79.5% (gists) → 80.3% (gists +
IRCoT) → **82.7%** (gist quota 20+10, `cot3`) against Hindsight `reflect` **82.3%**.

## Two ceilings

Accuracy is retrieval multiplied by answering. Measured on the same corpus:

| measurement | value |
|---|---|
| gold evidence in top-10 (1,536 answerable questions) | 67.7% |
| gold evidence in top-20 | 78.6% |
| gold evidence in top-50 | 88.1% |
| all evidence retrieved, @10 (questions with ≥2 evidence turns, n=409) | 18.8% |
| all evidence retrieved, @50 | 42.0% |
| accuracy when the evidence was retrieved (k=20 plain run) | 73.3% |
| accuracy when the evidence was not (k=20 plain run) | 38.5% |

The k=20 plain run's 64.6% decomposes as 75.5% hit × 73.3% + 24.5% miss × 38.5%. Both halves have
room: the retriever misses a quarter of the evidence, and the answer model loses roughly a quarter
of the questions it has the evidence for.

## Levers measured

| lever | result | cost | verdict |
|---|---|---|---|
| k=20 instead of k=10 | **64.6% accuracy (+3.4 points)**, token F1 0.454 → 0.508, evidence hit 67.7% → 75.5% | prompt roughly doubles in tokens | ship |
| evidence-then-answer prompt (`--answer-prompt cot`), k=20, all 10 conversations (1,986 q) | **68.3% vs 64.6% plain (+3.6)**, token F1 0.469 vs 0.508; cats 1–4 **62.2% vs 59.2%**; temporal 65.1 vs 50.8, open-domain 40.6 vs 29.2, multi-hop 42.6 vs 41.8, single-hop 70.2 vs 71.7, adversarial 89.2 vs 83.4 | one longer prompt, ~2 lines per answer | **current best** |
| reflect-style loop (`--reflect`: the answer model reads the first hits and plans re-queries), k=10, 1 conversation (199 q) | accuracy **60.8% vs 59.3%** plain k=10; the model asked for a re-query in only 31/199 questions; plain k=20 is 66.3% and plain k=30 is 67.8% on the same sample | up to 2 extra LLM calls per question | not a lever at this model — more context beats it |
| reflect loop with 3 rounds at k=20 + evidence-then-answer prompt, 3 conversations (497 q) | **73.2% vs 73.6%** without the loop; ~104 extra queries over 497 questions (≈19% of questions re-queried once); multi-hop 44.6 vs 45.9, temporal 81.1 vs 78.9, open-domain 42.9 vs 52.4, single-hop 75.0 = 75.0, adversarial 88.4 vs 89.3 | 1–3 extra LLM calls per question | still not a lever while the planner is `deepseek-flash` — it declares the excerpt sufficient |
| answer token cap 64 → 200 (`--answer-prompt cot`), same 497 q | **73.64% vs 73.64%** (no change); 17 answers were being cut off before `Final answer:` (`Evidence:` returned as the answer); token F1 0.508 → 0.514 | none | keep the cap (correctness), not a lever |
| relaxed answer format (`--answer-prompt cot2`: short sentence or list, ≤20 words instead of 1–6), same 497 q | **74.9% vs 73.6% (+1.2)**; single-hop 79.5 vs 75.0 (+4.5), adversarial 90.2 vs 89.3, temporal 80.0 vs 78.9, multi-hop 44.6 vs 45.9, open-domain 33.3 vs 52.4 (n=21); accuracy_when_hit 82.1% vs 80.9% | one longer prompt line | new best of the ATLAS prompt family |
| k=50 + evidence-then-answer prompt, same 497 q | **75.5% vs 73.6% at k=20**; evidence recall 88.1% vs 80.2%, multi-hop 56.8 vs 45.9 (+10.9), temporal 83.3, adversarial 85.7 drops; accuracy_when_hit **79.8% vs 80.9%** — more context does not lift the reader | 2.5× context per question | ceiling probe, not a default |
| two-hop merge: extra local searches on the names/dates the top-5 hits mention (`--two-hop`), same 497 q | **73.2% vs 73.6%**; evidence recall 80.0% vs 80.2% — the re-query returns the same atoms the first pass already had | 3–5 extra local searches (~35 ms each, no LLM) | no gain |
| graph arm: temporal-neighbour + entity-chain edges over atoms, Personalized PageRank from the top-5 hybrid hits, RRF fusion (`scripts/atlas-graph-probe.py`), same 497 q | evidence any@20 **80.8% → 81.0%**, all-evidence@20 **36.3% → 35.2%** (multi-hop all 34.3% → 31.4%) — a zero-LLM co-occurrence graph adds neighbours the retriever already had | ~20 ms per question, no LLM | no gain without LLM relation edges (see [DESIGN-NEXT.md](DESIGN-NEXT.md)) |
| IRCoT-style loop (`--ircot`, 2 rounds, k=20, `cot2`), same 497 q | **75.45% vs 74.85%** (+0.6); 171/497 questions re-queried (218 extra queries); single-hop 80.0 vs 79.5, temporal 82.2 vs 80.0, multi-hop 43.2 vs 44.6, evidence recall 80.2% unchanged; accuracy_when_hit 83.4 vs 82.1 | 1–2 extra LLM calls per question | kept; the loop cannot fix retrieval it does not change |
| **session gist atoms** (`scripts/atlas-make-gists.py`: one LLM pass per session writes 1–10 bullet facts as `[date]` atoms beside the verbatim turns; 68 sessions → 679 atoms), k=20 + `cot2`, same 497 q | **79.48% vs 74.85% (+4.6)**: multi-hop 52.7 vs 44.6, temporal 86.7 vs 80.0, single-hop 84.5 vs 79.5, adversarial 91.1 vs 90.2, open-domain 33.3 vs 33.3; turn-level evidence recall drops to 69.5% because gists take slots — accuracy rises anyway | 1 LLM call per session at ingest (~40 s for 3 conversations) | **the lever** |
| gists + IRCoT loop (`--ircot`, k=20, `cot2`), same 497 q | **80.28% vs 74.85% (+5.4)**: multi-hop 56.8, temporal 87.8, single-hop 84.5, open-domain 38.1, adversarial 90.2; re-queried 137/497 | +1–2 LLM calls per question | **current best on the 497 set** (Hindsight reflect 82.3) |
| same configuration, **full corpus** (1,986 q, 10 conversations, 2,666 gist atoms) | **77.8% overall / 73.6% on the 1,540 non-adversarial**: multi-hop 55.0, temporal 76.0, open-domain 37.5, single-hop 83.1, adversarial 92.2, 0 errors, 865 s; 635/1,986 questions re-queried once — [reports/locomo-full-cot2-ircot-gists.json](../reports/locomo-full-cot2-ircot-gists.json) | one LLM call per session at ingest | **headline** |
| **gist quota**: top-20 turns + 10 gist atoms (deep pool) with `cot3` + IRCoT, 497-q matched set | **82.7% vs Hindsight `reflect` 82.3%**: multi-hop 59.5, temporal 87.8, open-domain 71.4, single-hop 85.5, adversarial 91.1 — [reports/locomo-497-cot3-k20q10.json](../reports/locomo-497-cot3-k20q10.json) | 1 extra local search per question | **current best on the 497 set** |
| same configuration, full corpus (1,986 q) | **79.3% overall / 75.5% on the 1,540 non-adversarial**: multi-hop 58.9, temporal 77.0, open-domain 51.0, single-hop 83.4, adversarial 92.4, 0 errors, 2,531 s — [reports/locomo-full-cot3-k20q10.json](../reports/locomo-full-cot3-k20q10.json) | — | **headline** |
| quota variations on the 497 set (`cot3`, IRCoT): k=14+10 → 82.5%, k=16+12 → 82.1%, k=20+8 → 82.3%, k=24+8 → 81.1%, k=30+10 → 76.7% | the tunable is context mix, not size: more turns stop helping past 20 and hurt at 30 | — | k=20 + 10 gists |
| `--rescue` (refusal → deeper search k+20, ask again) on the 497 set | **82.7% = 82.7%** without it; multi-hop 63.5 vs 59.5, open-domain 61.9 vs 71.4 | +1–2 LLM calls on refusals | neutral, not adopted |
| ensembles: `vote` (cot2+cot3+cot5 shared retrieval) 80.9%, `self5` (5× cot3 majority) 81.9%, `ens4` (4 pipelines) 81.5% | none beats the best single config (82.7%); the offline majority of separate runs (83.3%) did not reproduce | 3–5× answer calls | rejected |
| `cot3` prompt (inference allowed for hypothetical/character questions), full corpus (1,986 q) | overall **77.74% vs 77.79%** (flat); open-domain **47.9% vs 37.5%** (+10.4), multi-hop 57.5 vs 55.0, temporal 75.1 vs 76.0, single-hop 82.4 vs 83.1, adversarial **90.1 vs 92.2** (−2.0, 12 refusals turned into confident wrong answers); cats 1–4 74.2 vs 73.6 | prompt only | rejected as a global prompt — the refusal clause is too loose |
| `cot4` prompt (factual-rule + inference-rule list), full corpus | **76.74%**; temporal 71.7 (−4.4), single-hop 81.3 (−1.8), open-domain 40.6, adversarial 93.7 | prompt only | rejected — explicit rule list makes the model cautious on dates |
| `cot5` prompt (refusal: "when no excerpt states the fact asked"; infer only for hypothetical/character), open-domain + adversarial subset (542 q) then full corpus (1,986 q) | subset: open-domain **42.7%** (cot2 37.5), adversarial **93.1%** (cot2 92.2) → looked like the best trade-off; **full corpus: 76.69% vs 77.79%** — open-domain fell back to 36.5%, temporal 70.4 vs 76.0, single-hop 81.9 vs 83.1, adversarial 93.3 | prompt only | rejected — the subset gain did not replicate |
| noise check on the open-domain category | n=96 questions: binomial 95% CI is about ±5 points, so differences of 10 points between prompt variants (37.5 → 47.9 for `cot3`) are ≈1.4 SE and not a reliable win. Report open-domain changes only with their n | — | treat open-domain prompt deltas as noise unless they hold in a second run |
| per-person **profile gist atoms** (`scripts/atlas-make-profiles.py`, 244 atoms: background, work, family/pets, hobbies, values, money, health, goals, traits), open-domain only (96 q) | **37.5% vs 42.7%** without profiles; evidence recall 54.4% vs 56.5% — they pushed useful session gists out of the top-20 | 1 LLM call per speaker | negative — drop |
| stronger embedder (bge-base-en-v1.5, 768-d instead of bge-small 384-d), same 497 q, evidence only | any@20 81.3% vs 80.8%, all-evidence@20 **33.0% vs 36.3%**, multi-hop all 30.0 vs 34.3 | 3× model size | not a lever |
| cross-encoder rerank over the top-20 (jina-reranker-v1-turbo-en), 3 conversations / 383 questions | evidence@1 **32.6% → 42.0% (+9.4)**, @5 60.3% → 66.3%, @10 72.9% → 75.7% (+2.9) | 0.5–1.5 s per query on CPU | implement as opt-in |
| rerank end-to-end, k=20, top-50 candidates (jina-reranker-v1-turbo-en), 1 conversation (199 q) | accuracy **65.3% vs 66.3%** baseline; evidence in the returned 20 **76.1% vs 82.7%** | ~2 s per query on CPU | keep opt-in, not default |
| rerank with `BAAI/bge-reranker-v2-m3-int8` over 50 candidates | ~1.7 s per query on this CPU; 2 of 10 conversations in 35 minutes | too slow at k=50 | only with a GPU or fewer candidates |
| stronger answer model (`deepseek-v4-pro`, thinking on), same k=10, 3 conversations | **59.4% vs 64.8%** baseline — worse | higher | not the lever |
| answer-prompt variants (convert relative times to dates, copy the exact words), same k=10, 3 conversations | plain **64.8%** · with citation suffix 65.8% · without citation 63.4% | one prompt | no clear win — plain stays |
| refuse-unless-quoted prompt (`--answer-prompt quote`), same k=10, 3 conversations | **55.5%** vs 64.8% plain; temporal 66.7% → 18.9%, adversarial 89.3% → 91.1% | one prompt | rejected — over-refuses |
| query expansion: question + 3 LLM rewrites fused by RRF, 383 questions | recall@10 **72.85% vs 72.85%** (no change); @20 81.98 vs 81.46; @1 31.85 vs 32.64 | one cheap LLM call + 4 searches | no gain |
| extraction on vs raw turns, 1 conversation (150 questions, k=10) | evidence found **72.7% raw turns vs 2.0% through the extractor**; 419 turns → 76 atoms | LLM extraction | extraction (built for durable user facts) drops QA-style detail |

Notes:

- **The reranker is a precision instrument, not a recall win.** It lifts rank 1 (+9.4 on 383
  questions) but demotes some evidence RRF had ranked 11–20, so at k=20 the returned set got worse.
  Use it where only the top hit is shown (one-memory surfaces, the thought gate).
- **The prompt win is in date handling and open-domain reasoning**, not in the small categories:
  temporal +14.3 points, open-domain +11.5, adversarial +5.8, multi-hop +0.7, single-hop −1.6.
  Token F1 goes down because the two-line answer carries an "In ..." phrasing.
- **The reflect loop was the Hindsight-style lever and did not pay at this model size**: the
  planner (`deepseek-flash`, same model as the answerer) declares the evidence sufficient and asks
  for nothing; when it does, the extra context is worth less than simply asking for k=30.
- **Extraction is additive, not the record.** It keeps durable user facts and drops most
  conversational detail, so ATLAS must keep verbatim turns retrievable (`atlas_observe`) and layer
  extracted atoms on top.

## What to do, in order

1. **Answer at k=20 with the evidence-then-answer prompt.** Measured 68.3% overall / 62.2% on the
   1,540-question basis, from 61.2% at the start (+7.1).
2. **Multi-evidence retrieval for multi-hop.** All evidence in the top-10 is 18.8%, multi-hop is
   42.6% even with the prompt. A second retrieval pass seeded by the first result, or a walk over
   `edges` after a relink, is the structural fix.
3. **Retry the reflect loop only with a stronger planner** (a model that reliably notices a
   missing fact) — not with `deepseek-flash`.
4. **Keep the reranker opt-in** for one-hit surfaces.
5. **Dual record:** verbatim turns plus extracted atoms, never extraction alone.
6. **Evaluation hygiene.** Cross-family judge check on every run (done for the baseline: 92.5%
   agreement), then LongMemEval and `sdebench`.

## Reproduce the diagnostics

```bash
# evidence-rank curve, no LLM calls, ~4 minutes
python scripts/atlas-locomo-curve.py --data locomo10.json --out reports/locomo-evidence-curve.json
# headline run (evidence-then-answer prompt, k=20, ~10 minutes, LLM calls)
DEEPSEEK_API_KEY=... python scripts/atlas-locomo.py --data locomo10.json \
    --out reports/locomo-k20-cot.json --k 20 --workers 8 --answer-prompt cot
# plain k=20 and k=10 baselines
DEEPSEEK_API_KEY=... python scripts/atlas-locomo.py --data locomo10.json \
    --out reports/locomo-k20.json --k 20 --workers 8
# reflect-style loop (retrieve -> read -> re-query), same model
DEEPSEEK_API_KEY=... python scripts/atlas-locomo.py --data locomo10.json \
    --out /tmp/reflect.json --samples 0 --k 10 --workers 8 --reflect
# extraction stage on the same questions
python scripts/atlas-extraction-eval.py --data locomo10.json --samples 0 --block 25
```

Per-question results: `reports/locomo-k10.json`, `reports/locomo-k20.json`,
`reports/locomo-k20-cot.json`, `reports/locomo-extraction-eval.json`.
