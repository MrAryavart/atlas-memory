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

What that says: re-querying with the same retriever keeps returning the same neighbourhood
(evidence recall never moves), and a better encoder does not fix the all-evidence ceiling either.
The untested levers are the ones that change *what is stored*: a gist/observation layer and
LLM-built relation edges — the two things Hindsight has and we do not.

1. **Gist atoms (RAPTOR-like, Hindsight's `observation` nodes).** At ingest, one LLM pass per
   session writes a short fact-dense note (people, dates, events, numbers); stored as atoms beside
   the verbatim turns and retrieved with them. Targets open-domain (42.9 vs 71.4), single-hop
   (80.0 vs 87.5) and the reading load that makes multi-hop fail. Keep raw turns always retrievable.
2. **LLM relation graph (HippoRAG-style).** OpenIE over the turns into relation edges (person —
   bought — X — on — date), PPR arm fused with hybrid. The free co-occurrence graph was flat, so
   this must carry the relations. Targets the multi-hop all-evidence ceiling (34-36%).
3. **Temporal edges**: `valid_from`/`valid_to` on relation edges, query-time cut by date
   (Zep/Graphiti). Targets temporal (82.2 vs 84.4) and the "what was true then" pattern.
4. **LongMemEval** as the second benchmark before any of this is called a win.

The IRCoT loop and the `cot2` prompt are kept (75.5% is the current best on the set).

Guardrails stay: one SQLite file, local embeddings, no LLM at ingest for the raw record, retrieval
under ~150 ms, answer path under ~2 s and ~2–3k tokens of context. Hindsight gets 82.3% at 29 s and
7 GB; beating it at 2 s and one file is the point.
