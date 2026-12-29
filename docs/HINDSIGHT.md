# Why Hindsight scores higher than ATLAS

Hindsight (arXiv 2512.12818, `hindsightai/hindsight`, MIT) reports 89.61 on LoCoMo and 91.4 on
LongMemEval in its paper, and 92.01 on the 2026 public leaderboard. ATLAS's own headline is 75.5% on
the 1,540 non-adversarial LoCoMo questions (79.3% on all 1,986 including the 446 adversarial, which
Hindsight's protocol excludes), at k=20 turns + 10 gists with per-session gist atoms, the `cot3`
prompt and a 2-round IRCoT loop (68.3% / 62.2% before the gist layer). This page separates **protocol** from
**architecture** and lists what Hindsight does that ATLAS does not.

Everything below is from Hindsight's own paper, README, release notes and benchmark page, fetched
2026-12-27. None of it is a head-to-head run by ATLAS.

## 1. Part of the gap is protocol, not architecture

| | ATLAS | Hindsight |
|---|---|---|
| answer step | **one** LLM call over the top-20 atoms with a two-line evidence-then-answer prompt, `deepseek-flash` | **reflect** — a reasoning loop over retrieved memories; their benchmark page states "answers each question with reflect" |
| judge | `deepseek-flash` (validated 92.5% agreement with `deepseek-v4-pro`) | `gemini-3.1-flash-lite` (their published benchmark page) |
| dataset | LoCoMo release, 1,986 questions (1,540 scored) | "LoCoMo-fixed", 1,502 questions — questions the conversation never answers, or where the wrong person is named, are **removed** |
| answer model | `deepseek-flash` | e.g. `gemma-4-26b-a4b` at 85.5 on their board; paper's 89.61–91.4 with a scaled backbone |
| extraction on? | **off** — turns stored verbatim with a `[date]` prefix | always on — retain runs an LLM over every chunk |
| latency per question | ~0.3 s (retrieval local, one answer call) | 10.6 s on their published row |

Two of those alone move a score: a reasoning loop (reflect) is allowed to look at a memory, write
down what it found, search again, and only then answer, which is exactly where ATLAS loses
multi-hop (41.8% at k=20) and temporal (50.8%); and a filtered question set removes the questions
whose gold answer is wrong.

Context: an independent 2026 audit found that giving a model the **whole conversation** (16–26k
tokens, no memory system at all) scores **92.62**, and that the ceiling for a perfect system on the
released answer key is **93.57** — about 6% of the key is wrong. So the top of this leaderboard is
saturated, and "how much better is X" above ~90 has little to do with memory quality.

## 2. What Hindsight actually does differently

**a) Retain is an LLM extraction + normalisation pipeline.** "Retain uses an LLM to extract key
facts, temporal data, entities, and relationships. It passes these through a normalization process
to transform extracted data into canonical entities, time series, and search indexes" (README, Core
Concepts). ATLAS has an extraction pipeline too (guardrailed JSON → atoms, review queue), but the
published LoCoMo numbers ran without it. This is the single biggest unmeasured gap on our side.

**b) Recall runs four retrievals in parallel, then reranks.** Semantic (vector), keyword (BM25),
graph (entity / temporal / causal links), and temporal (time-range filter); merged by RRF, then
ordered by a **cross-encoder reranker**, then trimmed to a token budget (README, Recall). ATLAS
runs two of the four — BM25 + vector + RRF — with `as_of`/`valid_until` usable but no automatic
temporal query parsing, `edges` stored but not folded into ranking, and the cross-encoder opt-in
(measured: +9.4 points of evidence@1, no gain at k=20 — [LOCOMO-IMPROVEMENTS.md](LOCOMO-IMPROVEMENTS.md)).

**c) Reflect is a separate reasoning layer.** It analyses existing memories, forms connections and
answers questions "that need deep thinking rather than lookup" (README). ATLAS's `atlas_reflect`
returns cited atoms and a prompt for the caller to synthesise — a bundle, not a loop.

**d) Memory has four types, not one.** World facts, the agent's own experiences, **observations**
(consolidated, evidence-backed beliefs with exact quotes and a proof count, refined — strengthened,
weakened, extended — rather than overwritten), and **mental models / pages** (standing answers
rewritten in the background; reading one is a database read with no retrieval or LLM call). ATLAS
has atoms plus persona/wiki/scenarios; there is no belief layer that merges many atoms into a
calibrated claim.

**e) Background consolidation is LLM-driven.** Observations are refined in the background as new
evidence arrives. ATLAS's curation (relink, conflicts → review queue, dedup sweep, decay) is
deterministic and runs inside the process that opens the store; conflicts are flagged, never
auto-resolved.

**f) Small purpose-built models for the small decisions.** `hs-decide-1-flash` (0.8B, decision
judgments inside recall/consolidation/reflect/pages), `hs-rerank-1` (114M), `hs-embed-1` (112M),
all Apache/MIT, eight languages. ATLAS uses bge-small locally and lets the host LLM do everything
else.

**g) Operational surface.** PostgreSQL + pgvector (or Oracle), background job queue, webhooks,
Prometheus metrics, per-bank isolation with disposition traits (skepticism, literalism, empathy),
secret/PII defence on retain, 60+ integrations, an LLM wrapper that retains and recalls
automatically, and a hosted cloud. ATLAS is a single SQLite file with an MCP server and Hermes
provider — deliberately smaller.

## 3. What ATLAS should copy, in order

1. **Run extraction inside the benchmark.** Until it is measured, every number is a lower bound on
   the shipped system. (`scripts/atlas-extraction-eval.py` measures it: raw turns vs the real
   extractor on one conversation.)
2. **A reflect-style answer path**: retrieve → read → re-query → answer, instead of one call over
   top-k. This targets ATLAS's weakest categories and the 4.8% of answers given with no supporting
   evidence.
3. **A temporal retrieval mode**: parse the question's time reference into a range, filter or boost
   by `created_at` / `valid_until` (the store now supports `as_of`; the ranking does not use it).
4. **Fold `edges` into ranking** so multi-hop questions pull the linked atom, not just the similar
   one (all-evidence@10 is 18.8% at k=20).
5. **Observations** — a consolidated belief layer with evidence quotes, built on top of atoms and
   `atom_sources`. This is what lets Hindsight answer "what do you know about Alice" in a single
   read.
6. Not worth copying: the server footprint, and chasing the leaderboard top, which is saturated
   (full context = 92.62 vs that ceiling).

## What ATLAS keeps as its own difference

One SQLite file, no server, no container, $0 per query and offline recall, provenance on every
claim (source_ref + veracity + explain breakdown), review-gated inferred claims, and a benchmark
harness in the repo that anyone can re-run.


## Head-to-head run (28 December 2026)

A matched run, ATLAS memory vs Hindsight 1.4.1 as the memory layer, same questions, same answer
model, same prompt, same judge.

**Protocol.** LoCoMo conversations conv-26, conv-30, conv-41 — 497 questions (385 answerable,
112 adversarial). `deepseek-flash` answers with the same `ANSWER_SYSTEM` prompt and is judged by
the same `deepseek-flash` judge as the ATLAS benchmark. ATLAS: `search(question, k=20, hybrid)` on
turns stored as atoms, no extraction. Hindsight: self-hosted `hindsight-api 1.4.1` (venv with
torch, embedded Postgres pg0, LLM provider `deepseek` / model `deepseek-flash`, local bge-small
embedder and `hs-rerank-1` cross-encoder); `retain` of one item per LoCoMo session with its date
and a speaker-prefixed transcript; waited until every background operation finished (0 pending,
0 failed; ~4,100 nodes across the ten conversation banks); `recall(budget="mid", max_tokens=1024)`.
Hindsight's reranker was capped at 60 candidates (`HINDSIGHT_API_RERANKER_MAX_CANDIDATES=60`)
because the shipped 300-candidate default took ~57 s per query on this CPU.

| system, same 497 questions | overall | multi-hop (74) | temporal (90) | open-domain (21) | single-hop (200) | adversarial (112) |
|---|---|---|---|---|---|---|
| ATLAS k=10, plain prompt | 64.8% | 37.8% | 55.6% | 28.6% | 69.5% | 88.4% |
| ATLAS k=20, plain prompt | 68.2% | 45.9% | 61.1% | 28.6% | 75.0% | 83.9% |
| **ATLAS k=20, evidence-then-answer prompt** | **73.6%** | 45.9% | 78.9% | 52.4% | 75.0% | 89.3% |
| **Hindsight recall + same plain prompt** | 72.2% | 44.6% | **80.0%** | 23.8% | 75.0% | 88.4% |
| **Hindsight `reflect` (its own reasoning loop, our judge)** | **82.3%** | **67.6%** | 84.4% | 71.4% | **87.5%** | 83.0% |
| **ATLAS k=20 turns + 10 gists, `cot3`, IRCoT** | **82.7%** | 59.5 | 87.8 | 71.4 | 85.5 | 91.1 |

| cost of one question | ATLAS | Hindsight |
|---|---|---|
| context returned | 2,902 chars (~725 tokens) | 4,594 chars (~1,150 tokens) |
| memory retrieval latency | 35 ms mean, 86 ms p95 | 5.4 s mean (after the cap above; 57 s at the shipped default) |
| install | one SQLite file and a pip package | 6.9 GB venv + embedded PostgreSQL |
| ingest of the 3 conversations | 0 LLM calls, local embeddings | LLM extraction + background consolidation, ~16 s per session |

**What the numbers say**

- On the matched protocol Hindsight's recall beats ATLAS's plain k=20 by **4.1 points** (72.2 vs
  68.2), and the whole difference is **temporal** (80.0 vs 61.1) — its date-window retrieval and
  time series work as advertised.
- ATLAS's evidence-then-answer prompt, applied to the same top-20 atoms, flips the result: **73.6
  vs 72.2** (+1.4), drawing on open-domain (52.4 vs 23.8) and closing temporal to 78.9 vs 80.0.
- Single-hop and multi-hop are a tie (75.0 and ~45). Hindsight's open-domain weakness (23.8) is
  what a single-call prompt from the same excerpts fixes without extra retrieval.
- Cost is not a tie: 35 ms vs 5.4 s per question, 1.6× less context, a single SQLite file against
  6.9 GB + Postgres, and no LLM at ingest.
- **Hindsight's own answer path is stronger than its recall path and stronger than ATLAS.**
  `POST /v1/default/banks/{bank}/reflect` (`budget="mid"`, `max_tokens=1024`) on the same 497
  questions, judged by the same `deepseek-flash` judge: **82.3% overall** (multi-hop 67.6,
  temporal 84.4, open-domain 71.4, single-hop 87.5, adversarial 83.0), 0 errors, mean **29.0 s**
  per question (server log: 3 iterations, 2 tool calls per reflect). It beats ATLAS's
  evidence-then-answer prompt (73.6%) by **8.7 points** — on multi-hop by 21.7, single-hop by
  12.5, open-domain by 19.0 (n=21), temporal by 5.6. After this run ATLAS's best on the same 497
  questions is 74.9% (relaxed `cot2` answer format) and 75.5% at k=50, so the gap is 6.8–7.4.
  ATLAS is better only on adversarial (89.3 vs 83.0). Token F1 is not
  comparable for reflect (its answers are markdown paragraphs; F1 0.099), so accuracy only.
- So Hindsight's published 85–92% band is not a judge artifact: with our judge, our prompt-free
  question set, the same answer model, `reflect` lands at 82.3% at 29 s per question and 7 GB of
  install. What ATLAS is missing is not a better prompt — it is the agentic loop over memory
  (query, read, re-query with a new query, answer) and the retrieval breadth it buys.
- Verified-not-the-limit: ATLAS's own reflect loop was one re-query by `deepseek-flash` at k=10 and
  gained 60.8% vs 59.3%. Rebuilt at k=20 with 3 rounds and the evidence-then-answer prompt on the
  same 497 questions it scores 73.2% vs 73.6% without the loop — the planner declares the excerpt
  sufficient in ~81% of questions and re-queries ~19% once ([reports/locomo-k20-cot-reflect.json]).
  The Hindsight loop does up to 3 iterations with 2 tool calls and its own query construction.
  Rebuilding that shape for ATLAS is the next lever, not a rerun of the old one.

[reports/locomo-k20-cot-reflect.json]: ../reports/locomo-k20-cot-reflect.json

Per-question records: [reports/hindsight-h2h.json](../reports/hindsight-h2h.json) (recall path),
[reports/hindsight-reflect.json](../reports/hindsight-reflect.json) (reflect path, 497 questions)
and [reports/hindsight-reflect-probe.json](../reports/hindsight-reflect-probe.json) (16-question
probe). Harness: `scripts/hindsight-eval.py` (`ingest`, `recall-cache`, `answer`) and
`scripts/hindsight-reflect-eval.py`.
