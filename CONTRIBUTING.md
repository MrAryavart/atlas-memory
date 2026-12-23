# Contributing to ATLAS

Thanks for taking a look. ATLAS is a local-first memory store for agents; the
core value is provenance and honesty about what is known, so contributions
that protect those properties are the most welcome.

## Ground rules (the design constraints)

1. **One store, views on top.** Do not add a second database for a new feature.
   Wiki pages, thoughts, telemetry, edges — all live in the same SQLite file.
2. **Never lose provenance.** New write paths must record `source_ref`; merges
   go to `atom_sources`; nothing is hard-deleted when supersede/merge works.
3. **Nothing inferred becomes a fact without a gate.** New derived writes go to
   `review_queue` (or an explicit review decision), never straight to `atoms`
   as `stated`.
4. **Skip hidden atoms.** Any query path over `atoms` must exclude
   `merged_into` rows and ids targeted by `supersedes` unless it asks for
   history (`include_superseded=True`).
5. **Similarity is not equivalence.** Any dedup/merge decision must pass
   `claims_compatible()` (changed unit values, negations, temporal variants
   are never folded).
6. **No fixed-cron capture, no network at query time.** Recall and embeddings
   are local. Optional extraction may call an LLM; document any new network use.

## Running the tests

Every suite is a self-contained script on a throwaway DB (no live store is
touched):

```bash
pip install sqlite-vec fastembed numpy
for t in tests/test_*.py; do python "$t" || exit 1; done
```

If you have a Python without those deps, the same suites run under any
interpreter where `import sqlite_vec, fastembed` works.

## Adding a feature

- Write the test first, in `tests/test_<topic>.py` following the existing
  `check(name, cond)` pattern and `RESULT: N passed, M failed` footer.
- Keep the public API in `store.py` (one class) and expose CLI/tool wiring in
  `cli.py` / `tools.py`; no new subsystem directories.
- If you add a table, add it to `SCHEMA_SQL` and an idempotent migration in
  `_migrate()`.
- Run the benchmark if you touch recall ordering: `python scripts/atlas-bench.py`.

## Reporting issues

Open an issue with: what you ran, what you expected, the atom/row you got
(redact personal text), and the relevant `explain=True` block if it is a
retrieval issue. That block (`fts_rank`, `vec_rank`, `vec_sim`, `rrf`,
`importance`, `confidence`, `score`) is usually enough to reproduce ranking
bugs.

## Scope notes

Known limits we are not pretending to have solved: wiki `private/fleet/public`
tiers are labels, not enforced access control; retrieval is full-corpus numpy
scan (comfortable to ~100k atoms); no cross-encoder reranker yet; extraction
quality is not benchmarked yet. PRs that move any of those are welcome.

## License

By contributing you agree your contribution is licensed under the MIT license.
