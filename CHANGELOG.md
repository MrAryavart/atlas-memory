# Changelog

## v0.6.0

- `search(..., explain=True)` and `atlas explain`: per-atom ranking breakdown
  (`fts_rank`, `vec_rank`, `vec_sim`, `rrf`, `importance`, `confidence`, `veracity`, `score`)
- `store.related(atom_id, hops=N)` / `atlas related`: recursive-CTE walk over `edges`
- JSONL portability: `export_jsonl` / `import_jsonl` / `atlas export|import`
- `ATLAS_EMBEDDING_MODEL` / `ATLAS_EMBEDDING_DIM` env vars
- verdicts nudge importance (`used` +0.05 capped 1.0, `outdated` ×0.85)
- 9 test suites, 165 checks

## v0.5.0

- `atom_sources` evidence table: dedup merges keep every incoming source, union tags,
  raise confidence to max, upgrade veracity to the stronger tag
- `verdict()` refuses to attach feedback to a recall that never returned the atom
- confidence-aware ranking: `score *= (0.7 + 0.3 * confidence)`
- README: Privacy and network section

## v0.4.0

- `search(mode="hybrid"|"fts"|"vec", feedback=bool)`
- tuned RRF: `k=10`, `RECALL_FTS_WEIGHT=0.35`, `RECALL_VEC_WEIGHT=1.0`
- `BENCHMARKS.md` + `scripts/atlas-bench.py` (retrieval ablation + thoughts gate)
- thoughts gate measurements: 14/20 relevant delivered, 10 correct, 0/20 false positives

## v0.3.0

- first public release: atoms with veracity, supersede chains, `merged_into` dedup,
  full-corpus hybrid recall, `recall_log` + verdict + report, proactive thoughts,
  wiki pages over atoms, consolidation scripts (`atlas-consolidate.py`,
  `atlas-dedup-sweep.py`, `atlas-reembed.py`)
- dedup guard: similarity is not equivalence (`claims_compatible()`)
- 7 test suites, 139 checks
