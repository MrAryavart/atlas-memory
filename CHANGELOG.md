# Changelog

## v0.8.0 — the one-click, self-maintaining release

**Install is one line and nothing has to be scheduled afterwards.**

```bash
curl -fsSL https://raw.githubusercontent.com/MrAryavart/atlas-memory/main/install.sh | sh
```

- **`install.sh`** — finds a usable Python 3.10+, builds a private environment
  (uv, venv, or `pip --user` as a last resort), installs, links `atlas`, and runs
  `atlas install`. It refuses to install the unrelated same-named PyPI package.
- **`atlas install`** — creates the store in `~/.atlas`, downloads the local embedding
  model, wires itself into every AI client it finds (Claude Desktop, Cursor, VS Code,
  Windsurf, Zed, Codex CLI) using MCP, and runs the first maintenance pass. Every file
  it edits is backed up first and recorded in `install.json`.
- **`atlas mcp`** — a dependency-free MCP stdio server: `atlas_recall`, `atlas_remember`,
  `atlas_observe`, `atlas_get`, `atlas_thoughts`, `atlas_verdict`, `atlas_wiki`,
  `atlas_review`, `atlas_report`, `atlas_status`. Its `initialize` instructions tell the
  client to recall before answering and observe after, so memory works without being asked.
- **Self-maintenance — no cron, no service, no audits to run.** `atlas_memory/maintenance.py`
  runs the whole pass (decay → relink → conflict flagging → review queue → dedup → ANALYZE)
  on a jittered 12 h ± 4 h interval, inside whichever process opens the store first, on a
  daemon thread, guarded by a lease row in `meta` so concurrent processes cannot collide.
  It writes its own audit report to `~/.atlas/reports/`. A failure is recorded and retried,
  never raised.
- **`atlas_memory/curation.py`** — the relink + conflict + dedup algorithms move out of
  `scripts/` and into the library (the scripts stay as thin wrappers). Nothing is ever
  deleted; contradictory near-duplicates are queued, not folded.
- **`atlas doctor` / `status` / `uninstall [--purge]`** — one command to check, one to read,
  one to undo exactly what install did.
- Store default moves to `~/.atlas` (`ATLAS_HOME`); an existing checkout install keeps using
  `data/atlas.db` so an upgrade never looks like an empty memory.
- Tests: 12 suites, **256 checks** (new: `test_maintenance.py`, `test_installer.py`, `test_mcp.py`).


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
