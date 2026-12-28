# What the literature suggests, mapped to ATLAS's measured gaps

Written after the 497-question head-to-head with Hindsight 1.4.1 (see [HINDSIGHT.md](HINDSIGHT.md)).
Every number below is measured on that set unless it is marked as a software-paper result.

## 1. The gap is in reading, not in the memory layer

| system (497 q, same judge, `deepseek-flash`) | overall | multi-hop | temporal | open-domain | single-hop | adversarial |
|---|---|---|---|---|---|---|
| ATLAS recall k=20 + plain prompt | 68.2% | 45.9 | 61.1 | 28.6 | 75.0 | 83.9 |
| ATLAS recall k=20 + evidence-then-answer prompt (`cot`) | 73.6% | 45.9 | 78.9 | 52.4 | 75.0 | 89.3 |
| Hindsight **recall** + our plain prompt | 72.2% | 44.6 | 80.0 | 23.8 | 75.0 | 88.4 |
| Hindsight **reflect** (3 iterations, 2 tool calls) | **82.3%** | **67.6** | 84.4 | 71.4 | **87.5** | 83.0 |

Hindsight's *memory layer* alone is not ahead of ours on multi-hop (44.6 vs 45.9) or single-hop
(75.0 = 75.0); it is ahead on temporal (80.0 vs 61.1). The +8.7 comes from `reflect`: the same memory
read several times before answering. So the improvement target is an answer loop, not a new store.

Two structural measurements that say where a loop has to act:

- gold evidence in the top-20: **80.8%** of answerable questions (any evidence), but **all** of it
  for only **36.3%** (multi-hop: any 78.4%, all 34.3%).
- a graph walk over the atoms (temporal-neighbour edges + entity-chain edges, Personalized PageRank
  seeded by the top-5 hybrid hits, RRF-fused; no LLM) changed none of it: any 80.8 → 81.0%, all
  36.3 → 35.2%, multi-hop all 34.3 → 31.4%. The walk adds neighbours that are already near the hits.

## 2. Papers worth taking ideas from

| paper | idea | what it claims | what ATLAS should take |
|---|---|---|---|
| **IRCoT** — Trivedi et al., ACL 2023, [2212.10509](https://arxiv.org/abs/2212.10509) | interleave retrieval with chain-of-thought: the *next reasoning sentence* writes the query, retrieved facts extend the CoT | up to +21 retrieval, +15 QA on HotpotQA / 2WikiMultiHopQA / MuSiQue / IIRC; works with small models | our reflect loop asked a separate planner "DONE or query?" and got DONE on ~81% of questions. IRCoT never asks a planner — the reasoning writes the next query. Rebuild the loop this way: one model, one prompt, `Search: <query>` inline, 2 rounds |
| **HippoRAG** — Gutiérrez et al., NeurIPS 2024, [2405.14831](https://arxiv.org/abs/2405.14831); **HippoRAG 2** ICML 2025, [2502.14802](https://arxiv.org/abs/2502.14802) | entity-relation graph built by an LLM (OpenIE) + Personalized PageRank | up to +20% multi-hop; single-step PPR matches iterative retrieval at 10–20× lower cost and 6–13× lower latency; HippoRAG 2 +7% associative memory | the graph needs *relations*, not just co-occurrence: our free edges (time-adjacent turns + shared names) gave +0.3 points. Retry only as an LLM-built relation graph, as an optional arm |
| **Zep / Graphiti** — Rasmussen et al., [2501.13956](https://arxiv.org/abs/2501.13956) | temporally-aware knowledge graph with validity intervals on edges | DMR 94.8 vs 93.4 (MemGPT); LongMemEval up to +18.5% accuracy with ~90% lower latency | ATLAS versions *atoms* (`supersedes`, `as_of`) but edges carry no validity window. Add `valid_from`/`valid_to` to relation edges; answer "what was true in May 2023" by cutting edges, not just atoms |
| **RAPTOR** — Sarthi et al., ICLR 2024, [2401.18059](https://arxiv.org/abs/2401.18059) | recursive embedding + clustering + summaries, retrieved at several abstraction levels | improves long-document QA | we have no summary level: every atom is a raw turn. Hindsight's `observation` nodes (LLM-condensed facts per entity) are this layer. Add session/entity *gist* atoms beside verbatim turns (the extraction eval showed summaries must be additive, never the record) |
| **A-MEM** — Xu et al., NeurIPS 2025, [2502.12110](https://arxiv.org/abs/2502.12110) | Zettelkasten notes: keywords, tags, context, links to historical notes; new notes may update older notes' context | beats baselines across six models | ATLAS atoms carry `kind`/`tags`/`importance` but no auto keywords or evolving context. Cheap version: auto-tag entity + date + topic on put, link on overlap — feeds the graph arm |
| **StructRAG** — Li et al., 2024, [2410.08815](https://arxiv.org/abs/2410.08815) | infer the best structure (table/graph/tree) for the question, restructure, then reason | SOTA on knowledge-intensive reasoning | later; per-question structure choice costs an LLM call and is hard to keep under 1 s |
| **MemoryOS** — Kang et al., 2025, [2506.06326](https://arxiv.org/abs/2506.06326) | short/mid/long-term tiers with heat-based promotion | product-memory framing, not QA | already partly in ATLAS's decay/importance; not a LoCoMo lever |
| **LongMemEval** — Wu et al., 2025, [2410.10813](https://arxiv.org/abs/2410.10813) | five abilities: extraction, multi-session reasoning, temporal reasoning, knowledge updates, abstention | — | the right second benchmark: our versioning (`supersedes`, `as_of`) and abstention are unmeasured there |

## 3. The build order (each step measured on the 497 set, same judge)

**Results of the first round of tests are in the table below** — the paper ideas did not carry the
8.7 points by themselves:

| test | result (497 q) |
|---|---|
| IRCoT-style loop (`--ircot`, 2 rounds, k=20, `cot2` prompt) | **75.45% vs 74.85%** for cot2 without the loop (+0.6); re-queried 171/497 questions (218 extra queries); single-hop 80.0 vs 79.5, temporal 82.2 vs 80.0, multi-hop 43.2 vs 44.6, evidence recall unchanged at 80.2% |
| stronger embedder (bge-base 768-dim instead of bge-small 384) | evidence any@20 81.3% vs 80.8%, all-evidence@20 **33.0% vs 36.3%**, multi-hop all 30.0 vs 34.3 — a better vector model moves "some evidence" up, not "all evidence" |
| zero-LLM graph arm (temporal + entity edges, PPR) | any@20 80.8 → 81.0%, all@20 36.3 → 35.2% — flat |
| **session gist atoms** (1 LLM pass per session → 679 bullet atoms beside the turns; 68 sessions) + `cot2`, k=20 | **79.48% vs 74.85% (+4.6)**: multi-hop 52.7, temporal 86.7, single-hop 84.5, adversarial 91.1, open-domain 33.3 (n=21); turn-level evidence recall falls to 69.5% because gists take slots |
| gists + IRCoT loop (`--ircot`), k=20, `cot2` | **80.28% vs 74.85% (+5.4)**: multi-hop 56.8, temporal 87.8, single-hop 84.5, open-domain 38.1, adversarial 90.2; re-queried 137/497 — 2.0 points from Hindsight's `reflect` (82.3) |

What that says: the encoder and the re-query loop do not move the all-evidence ceiling; **a summary
layer does** — one LLM pass per session wrote 679 gist atoms and the score jumped +4.6 points at
k=20, almost closing the temporal gap (86.7–87.8 vs Hindsight 84.4) and bringing single-hop to
84.5 (Hindsight 87.5). The remaining gap is multi-hop (56.8 vs 67.6) and open-domain (n=21).

The prompt-only attempts at open-domain (n=96, ±5 points at 95% CI): `cot3` inference-allowed
47.9% overall-corpus (vs 37.5), `cot4` 40.6, `cot5` 36.5 with a subset run at 42.7 that did not
replicate; adversarial refusal fell 2.0 points under `cot3`. None of it holds above noise, so the
headline stays `cot2`. Per-person profile gists (244 atoms) scored 37.5 vs 42.7 without them —
negative. Open-domain needs a different mechanism (retrieval of evidence for abstract questions is
only 56%), not another prompt.

Still to try, in order: (a) gist kinds — one gist per entity (person/place/object) in addition to
per session, and gists at 5-turn granularity; (b) LLM relation edges (HippoRAG) on top of gists,
PPR fused with hybrid, for the multi-hop all-evidence ceiling; (c) `valid_from`/`valid_to` on
edges; (d) LongMemEval as the second benchmark; (e) full 10-conversation headline run with the
gist + IRCoT configuration (done: 77.8% / 73.6%).

Guardrails stay: one SQLite file, local embeddings, no LLM at ingest for the raw record, retrieval
under ~150 ms, answer path under ~2 s and ~2–3k tokens of context. Hindsight gets 82.3% at 29 s and
7 GB; beating it at 2 s and one file is the point.
