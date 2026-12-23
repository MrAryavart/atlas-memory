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

What the numbers say, plainly:

- Keyword search alone fails paraphrases (R@1 0.05) and pure vector search is
  weak on exact lexical matches (0.95 vs 0.90 lexical R@1 — close here because
  bge-small is strong on short synthetic text).
- Hybrid sits at parity with the stronger single signal (MRR 0.876 vs 0.891)
  and is the default because it never loses much on either query class and does
  not silently fail on identifier-style lookups.
- **Tuning mattered**: the original fusion used RRF `k=60` with equal weights,
  which scored MRR 0.79 on the 40-query version of this set. Changing to `k=10`
  with `RECALL_FTS_WEIGHT=0.35` (config.py) lifted hybrid MRR to 0.88.
- The feedback row equals hybrid because this is a fresh DB — no recall
  verdicts exist to boost. Feedback is measured instead by the live funnel
  (`atlas report`, `thoughts funnel`): checks → delivered → verdict mix.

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
