# Why Hindsight scores higher than ATLAS

Hindsight (arXiv 2512.12818, `hindsightai/hindsight`, MIT) reports 89.61 on LoCoMo and 91.4 on
LongMemEval in its paper, and 92.01 on the 2026 public leaderboard. ATLAS's own headline is 62.2% on
the 1,540 non-adversarial LoCoMo questions (68.3% on all 1,986 including the 446 adversarial, which
Hindsight's protocol excludes), at k=20 with the evidence-then-answer prompt. This page separates **protocol** from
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
