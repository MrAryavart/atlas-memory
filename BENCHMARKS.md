# Benchmarks

Reproducible numbers for the retrieval and proactive-recall claims. Run them
yourself:

```bash
python scripts/atlas-bench.py
```

## Method

- **Corpus**: a deterministic synthetic set on a throwaway DB — 20 gold facts,
  10 identifier facts, 300 auto-generated distractors (330 atoms).
- **Queries**: 50 in total — 20 lexical (share words with the fact), 20
  paraphrased (almost no word overlap), 10 exact-identifier lookups (`NET-4471`,
  `PO-20931`, `HR-07`, …).
- **Metric**: the gold atom's rank in the top 5 (`limit=5`): Recall@1,
  Recall@5, MRR. Single run, seed fixed.
- `fts` = SQLite FTS5/BM25 only. `vec` = local bge-small cosine only.
  `hybrid` = RRF fusion of both + importance boost (the default).
- **Thoughts gate**: 20 relevant contexts (the paraphrased questions) and 20
  irrelevant ones (unrelated questions). Counts how often the gate delivers a
  thought and whether the delivered atom is the right one.

## Retrieval

| mode | Recall@1 | Recall@5 | MRR | lexical R@1 | paraphrase R@1 | identifier R@1 |
|---|---|---|---|---|---|---|
| fts (BM25 only) | 0.580 | 0.660 | 0.609 | 0.90 | 0.05 | 1.00 |
| vec (cosine only) | 0.840 | 0.980 | 0.891 | 0.95 | 0.65 | 1.00 |
| **hybrid (RRF + importance)** | **0.820** | **0.980** | **0.876** | 0.90 | 0.65 | 1.00 |
| hybrid + feedback boost | 0.820 | 0.980 | 0.876 | 0.90 | 0.65 | 1.00 |
| baseline: recency (latest 5) | 0.020 | 0.100 | 0.046 | — | — | — |
| baseline: importance (top 5) | 0.020 | 0.100 | 0.046 | — | — | — |

What the numbers say, plainly:

- Keyword search alone fails paraphrases (R@1 0.05) and pure vector search is
  weak on exact lexical matches (0.95 vs 0.90 lexical R@1 — close here because
  bge-small is strong on short synthetic text).
- Hybrid sits at parity with the stronger single signal (MRR 0.876 vs 0.891)
  and is the default because it never loses much on either query class and does
  not silently fail on identifier-style lookups.
- Query-independent baselines (newest 5, most important 5) score 0.02 R@1:
  ordering by recency or importance is not retrieval.
- **Tuning mattered**: the original fusion used RRF `k=60` with equal weights,
  which scored MRR 0.79 on the 40-query version of this set. Changing to `k=10`
  with `RECALL_FTS_WEIGHT=0.35` (config.py) lifted hybrid MRR to 0.88.
- The feedback row equals hybrid because this is a fresh DB — no recall
  verdicts exist to boost. Feedback is measured instead by the live funnel
  (`atlas report`, `thoughts funnel`): checks → delivered → verdict mix.

## LoCoMo

Full LoCoMo runs (1,986 questions, `locomo10.json`, ATLAS 0.8.0, `deepseek-flash` answer and judge):
**79.3% overall accuracy** at k=20 turns + 10 gist atoms with per-session gist atoms beside the
verbatim turns, the `cot3` prompt and a 2-round IRCoT loop (**75.5%** on the 1,540 non-adversarial
questions vendors report), 0 errors. Earlier: 77.8% / 73.6% with `cot2`, 68.3% at k=20 with the
evidence-then-answer prompt, 64.6% plain k=20 and 61.2% at k=10 (0.454 token F1, 68.3%
evidence-in-top-10). Per-category numbers, the judge check, the caveats and the diagnostics:
[docs/BENCHMARK-LOCOMO.md](docs/BENCHMARK-LOCOMO.md),
[docs/LOCOMO-IMPROVEMENTS.md](docs/LOCOMO-IMPROVEMENTS.md), [docs/DESIGN-NEXT.md](docs/DESIGN-NEXT.md).
Harness: `scripts/atlas-locomo.py`.

## LongMemEval

Oracle split (evidence sessions only), 500 questions, official per-type judge prompts,
`deepseek-flash` answer and judge: **82.6% overall** (single-session-user 92.9, single-session-assistant
100.0, single-session-preference 56.7, multi-session 72.9, temporal-reasoning 80.5, knowledge-update
91.0, abstention 96.7), 0 errors, 3,059 s. Method, split notes and why it is not comparable with
Hindsight's S-split 91.4%: [docs/BENCHMARK-LONGMEMEVAL.md](docs/BENCHMARK-LONGMEMEVAL.md).

## How this relates to other memory systems

No head-to-head runtime numbers against Mem0, Zep/Graphiti, Letta or Hindsight
have been run by this project — a fair comparison needs the same corpus, same
answer model and same judge, and none of those were published runs. What can be
compared today is the design contract:

| | ATLAS | Mem0 | Zep / Graphiti | Letta | Hindsight |
|---|---|---|---|---|---|
| primary store | one SQLite file, local | hosted or OSS + vector store | graph DB (Neo4j etc.) | Postgres/pgvector | Postgres + vector |
| retrieval | FTS5 + local bge-small, RRF | LLM extraction + vector | temporal knowledge graph | vector over archival memory | multi-strategy bank search |
| claim lifecycle | `supersedes` + `merged_into` + `atom_sources` | add/update/delete by LLM | edge invalidation by time | block rewrite by LLM | consolidation rewrite |
| provenance | every atom has `source_ref` + veracity | metadata | edges with episodes | block history | source documents |
| human view | wiki rendered over atoms | dashboards | graph UI | memory blocks | profiles |
| proactive recall | `thoughts` gate (relevance floor, cooldown, learns) | no | no | no | thoughts (LLM-driven) |
| cost at query time | $0, offline | embedding/LLM calls | embedding calls | depends | LLM calls |

The honest summary: ATLAS trades scale and LLM-driven extraction for local
control, explicit provenance and deterministic behaviour. If you need millions
of memories or managed infrastructure, Zep/Letta class systems are the right
tool. If you want your agent's memory to fit in one auditable file and cost
nothing to query, that is the trade ATLAS makes.

## Thoughts gate

| measure | result |
|---|---|
| relevant contexts with a thought delivered | 14 / 20 |
| delivered thoughts that were the correct atom | 10 / 14 |
| irrelevant contexts that triggered a thought | 0 / 20 |

The gate is deterministic: cosine floor 0.62, per-atom 12 h cooldown, and
suppression after two `already_knew` verdicts with zero `used`. On this set it
stays silent on unrelated context (0/20 false positives) and delivers the right
atom half the time.

## Not yet measured

- **sdebench** (the public, 61-task agent benchmark from the Hindsight
  "Thoughts" work) — requires running an agent loop with ATLAS as its memory
  backend; this script only measures retrieval in isolation.
- Longer corpora (10k+ atoms), multi-seed variance, and cross-embedding-model
  comparisons.
- Extraction precision/recall (does the LLM extraction stage capture the right
  claims from real conversations?).

These are the next measurements, not claims.
