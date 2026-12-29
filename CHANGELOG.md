# Changelog

All notable changes to ATLAS are documented here.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and this project
adheres to [Semantic Versioning](https://semver.org/). Pre-1.0, a breaking change bumps the minor
number and a fix bumps the patch — see [docs/RELEASING.md](docs/RELEASING.md).

## [Unreleased]

_Nothing yet._

## [0.9.0] - 2026-12-29

### Changed

- README rewritten for a general audience: plain-language explanation first, engineering detail
  after; commands, limits, benchmarks and the privacy/network section kept and moved into place.
- Project management: contributing guide with the branch model and Conventional Commits, code of
  conduct, security policy, roadmap, release/versioning policy, issue and PR templates, Dependabot,
  `pr-title` and `release` workflows, `ruff` lint in CI, `main` branch protection.
- `ruff` adopted with a deliberately small rule set (pycodestyle errors + pyflakes); the few real
  findings it reported are fixed (a missing `typing` import in `cli.py`, unused imports).
- Version policy: releases are tagged at release time; PRs do not bump versions.
- README: the 1:32 walkthrough is embedded as an inline player (GitHub user-attachment, 4.1 MB cut
  re-encoded at 300 kbps — the previous 8.4 MB cut is replaced in `docs/media/`); the preview GIF and
  poster files were removed with it.

### Added

- `docs/RELEASING.md`, `docs/COMPARISONS.md`, `ROADMAP.md`, `SECURITY.md`, `CODE_OF_CONDUCT.md`
- `.github/ISSUE_TEMPLATE/*`, `.github/PULL_REQUEST_TEMPLATE.md`, `.github/dependabot.yml`
- CI: `lint` job (`ruff check .`), `pr-title` workflow, `release` workflow (notes from this file on a tag)
- `pyproject.toml`: `[dev]` extra, `[tool.ruff]` configuration
- LoCoMo harness `scripts/atlas-locomo.py` and the first published run: 61.2% accuracy on 1,986
  questions (k=10, `deepseek-flash` answer and judge, no LLM extraction), 68.3% evidence-in-top-10;
  results in `reports/locomo-k10.json`, method in `docs/BENCHMARK-LOCOMO.md`
- Automatic versioning on changed values: `put()` chains a restated claim with a new value onto the
  one it replaces (same value-bearing claim, wording Jaccard >= 0.6, no history/negation marker,
  versioned kinds only) and writes a `supersedes` edge; returned record carries `auto_superseded`.
  `put(auto_version=False)` disables it; `ATLAS_VERSION_SIM` (default 0.80) is the candidate floor
- `history(atom_id)` / `atlas history <id>`: full version chain, newest first; `atlas_history` tool
- `search(as_of=...)` / `atlas_get --as-of`: recall as memory stood on a date (later atoms hidden,
  versions superseded after that date still visible); MCP `atlas_recall` accepts `as_of`
- Cross-chat freshness fix: the idle-extraction trigger could never fire (it was
  checked right after the timestamp was reset), so turns buffered in one chat could
  wait for 40 messages or session end before another chat saw them. `on_turn_start`
  and `prefetch` now run the idle check, flushing turns left by a gap at the next turn
- `tests/test_versions.py` (29 checks) + 2 cross-chat checks in `tests/test_extraction.py`;
  suite counts now 14 suites / 301 checks
- Head-to-head vs Hindsight 1.4.1 (self-hosted, embedded Postgres, deepseek-flash): 497 LoCoMo
  questions, same answer model / prompt / judge — Hindsight recall 72.2% (temporal 80.0, open-domain
  23.8) vs ATLAS k=20 plain 68.2% and ATLAS k=20 evidence-then-answer 73.6%; recall 5.4 s vs 35 ms,
  context 4.6k vs 2.9k chars. `scripts/hindsight-eval.py`, `reports/hindsight-h2h.json`,
  `reports/hindsight-reflect-probe.json` (16-q reflect probe: 12/16, 15.5 s/q). Method + numbers in
  `docs/HINDSIGHT.md`
- Hindsight `reflect` (its own agentic answer loop) measured on the same 497 questions with the
  same judge: **82.3%** (multi-hop 67.6, temporal 84.4, open-domain 71.4, single-hop 87.5,
  adversarial 83.0), 0 errors, 29.0 s per question — 8.7 points above ATLAS's best (73.6%).
  `scripts/hindsight-reflect-eval.py`, `reports/hindsight-reflect.json`
- ATLAS's own reflect loop re-measured at k=20 / 3 rounds / evidence-then-answer prompt on the same
  497 questions: **73.2% vs 73.6%** without the loop (no gain; planner re-queried ~19% of questions
  once) — `reports/locomo-k20-cot-reflect.json`, `docs/LOCOMO-IMPROVEMENTS.md`
- New 2:03 memory walk-through video (`docs/media/atlas-demo.mp4`, 5 MB, 1080p; source
  `~/Documents/Video/atlas-demo`): what happens to one fact — the turn atom, the gist layer, the
  two-quota recall, the IRCoT loop, the `cot3` answer, `supersedes` ($2.99 → $3.15) and `as_of`
  ($2.99 on a past date). New `docs/HOW-IT-WORKS.md` is the same story in plain text.
- LongMemEval oracle split measured with `scripts/atlas-longmemeval.py` (official per-type judge
  prompts, deepseek-flash judge, 500 q, 0 errors): **82.6%** overall — knowledge-update 91.0,
  single-session-user 92.9, single-session-assistant 100.0, single-session-preference 56.7,
  multi-session 72.9, temporal-reasoning 80.5, abstention 96.7. `docs/BENCHMARK-LONGMEMEVAL.md`,
  `reports/longmemeval-atlas-oracle.json`. Not comparable with Hindsight's S-split 91.4% (different
  split, reader and judge).
- **New headline: 79.3% overall / 75.5% on the 1,540 non-adversarial LoCoMo questions** (1,986 q,
  0 errors) with `cot3` (inference allowed for hypothetical/character questions, refusal only when
  no excerpt states the fact), a gist quota of top-20 turns + 10 gist atoms, and the 2-round IRCoT
  loop. On the 497-question matched head-to-head set this is **82.7% vs Hindsight 1.4.1 `reflect`
  82.3%** (same answer model and judge). Also measured on the 497 set: quota variations (k=14+10
  82.5%, k=24+8 81.1%, k=30+10 76.7%), `--rescue` 82.7% (neutral), ensembles `vote` 80.9%, `self5`
  81.9%, `ens4` 81.5% (all below the best single config). New harness flags `--gist-quota`, `--answer-prompt cot3|cot4|cot5|cot6|vote|self5|ens4`, `--categories`, `--rescue`;
  `scripts/atlas-longmemeval.py` (LongMemEval harness, official per-type judge prompts).
  Reports: `reports/locomo-full-cot3-k20q10.json`, `reports/locomo-497-cot3-k20q10.json`
- Open-domain investigation (96 LoCoMo questions, `cot3`–`cot5` prompt variants, `--categories 3,5`):
  the category is inference questions and `cot2` refused 44 of 60 wrong answers; inference-allowed
  prompts moved open-domain 37.5 → 47.9 (`cot3`, full corpus) but cost 2.0 points on adversarial
  refusal and did not replicate (`cot5` full: 76.69% overall, open-domain 36.5%). n=96 → ±5 points
  95% CI, so the prompt deltas are within noise — headline stays `cot2` at 77.8%.
  Per-person profile gist atoms (`scripts/atlas-make-profiles.py`, 244 atoms) hurt open-domain
  (37.5 vs 42.7). Reports: `reports/locomo-full-cot3-ircot-gists.json`,
  `reports/locomo-full-cot4-ircot-gists.json`, `reports/locomo-full-cot5-ircot-gists.json`,
  `reports/locomo-od-profiles-cot5.json`
- **Full-corpus headline: 77.8% overall / 73.6% on the 1,540 non-adversarial LoCoMo questions**
  (1,986 q, 0 errors, 865 s) with session gist atoms (2,666 for 10 conversations), `cot2` prompt and
  2-round IRCoT loop at k=20; multi-hop 55.0, temporal 76.0, open-domain 37.5, single-hop 83.1,
  adversarial 92.2. Previous headline 68.3% / 62.2%. README, BENCHMARKS, BENCHMARK-LOCOMO,
  COMPARISONS, HINDSIGHT and LOCOMO-IMPROVEMENTS updated; `reports/locomo-full-cot2-ircot-gists.json`,
  `reports/locomo-gists-10conv.json`
- **Session gist atoms** (`scripts/atlas-make-gists.py`, one LLM pass per session → `[date]` bullet
  atoms beside the verbatim turns; `atlas-locomo.py --gist-file`): on the 497-q set, k=20 + `cot2`
  **79.48% vs 74.85%** (+4.6; multi-hop 52.7, temporal 86.7, single-hop 84.5), and with `--ircot`
  **80.28%** (+5.4; multi-hop 56.8, temporal 87.8, single-hop 84.5, open-domain 38.1) — 2.0 points
  from Hindsight `reflect` (82.3). Reports: `reports/locomo-k20-cot2-gists.json`,
  `reports/locomo-k20-cot2-ircot-gists.json`, `reports/locomo-gists-3conv.json`
- Literature pass + design note `docs/DESIGN-NEXT.md` (IRCoT, HippoRAG 1/2, Zep/Graphiti, RAPTOR,
  A-MEM, StructRAG, MemoryOS, LongMemEval) and three tests on the 497-q set: IRCoT-style loop
  (`--ircot`) **75.45% vs 74.85%** (new best, +0.6); zero-LLM graph arm (temporal + entity edges,
  PPR) evidence any@20 80.8→81.0%, all@20 36.3→35.2% (flat); stronger embedder bge-base 768
  any@20 81.3%, all@20 33.0% (not a lever). `scripts/atlas-graph-probe.py`,
  `reports/locomo-k20-cot2-ircot.json`, `reports/locomo-graph-probe.json`
- LoCoMo levers measured on the 497-question head-to-head set: answer token cap 64→200 (no accuracy
  change, 17 truncated answers fixed); relaxed answer format `--answer-prompt cot2` **74.9% vs
  73.6%** (+1.2, single-hop 79.5 vs 75.0); `--two-hop` local re-query **73.2%** (no gain, evidence
  unchanged); k=50 + prompt **75.5%** (evidence recall 88.1% vs 80.2%, multi-hop 56.8 vs 45.9,
  accuracy_when_hit 79.8% vs 80.9%). Reports under `reports/locomo-k20-cot2.json`,
  `reports/locomo-k20-cot-twohop.json`, `reports/locomo-k20-cot-cap200.json`,
  `reports/locomo-k50-cot.json`
- LoCoMo harness: `--reflect` / `--reflect-rounds` / `--reflect-cap` (retrieve → read → re-query
  loop using the answer model) and `--answer-prompt cot` (two-line evidence-then-answer prompt).
  Headline run at k=20 with the prompt: **68.3%** overall, 62.2% on the 1,540 non-adversarial
  questions (+3.6 over plain k=20, +7.1 over k=10); reflect measured 60.8% vs 59.3% plain on one
  conversation — no gain at this model size. `reports/locomo-k20-cot.json` committed
- Conflict surfacing at recall: `store.conflicts_for(ids)` reads `may_conflict` edges and the
  prefetch block adds a NOTE to the older atom naming the newer conflicting value and its id
  (`tests/test_conflicts.py`, 8 checks)
- LoCoMo: `--answer-prompt quote` (refuse-unless-quoted) measured at 55.5% vs 64.8% plain — rejected;
  query-expansion experiment at recall@10 72.85% vs 72.85% — no gain; new
  `scripts/atlas-extraction-eval.py`: through the extractor, evidence found drops 72.7% → 2.0%
  (419 turns → 76 atoms) on one conversation — extraction is additive, verbatim turns stay
- `docs/HINDSIGHT.md`: protocol vs architecture analysis of why Hindsight scores higher
- LoCoMo harness `--answer-prompt strict` (date conversion + exact words) — tested on 497 questions
  against the plain prompt: 65.8% with a citation suffix, 63.4% without, 64.8% plain — no clear win,
  plain stays the default
- Optional local cross-encoder rerank in recall: `ATLAS_RERANK_MODEL` / `ATLAS_RERANK_TOP_N` env,
  `search(..., rerank=True|False|None)`, `rerank_score` on atoms and `explain["rerank"]`; off by
  default, falls back silently if the model is missing or fails; `tests/test_rerank.py` (14 checks)
- LoCoMo diagnostics (`docs/LOCOMO-IMPROVEMENTS.md`, `scripts/atlas-locomo-curve.py`): evidence-rank
  curve (67.7% at top-10, 78.6% at top-20, 88.1% at top-50), k=20 run at 64.6% accuracy,
  cross-encoder rerank over top-20 (evidence@1 32.6% → 42.0%, @10 +2.9), stronger answer model
  tested and ruled out (59.4% vs 64.8% on the same subset); reranker end-to-end probe at k=20 was
  flat-to-worse (65.3% vs 66.3% on one conversation, evidence@20 76.1% vs 82.7%) so it stays
  opt-in; harness now records evidence hits and accepts `--rerank`
- `ATLAS_EMBED_THREADS`: optional onnxruntime thread cap (`atlas_memory/embedding.py`) so several
  processes can share one CPU instead of oversubscribing it; `scripts/atlas-longmemeval.py --offset`
  for sharded LongMemEval runs
- LongMemEval **S split** (500 questions, 45–50 sessions each) attempted on a 4-core laptop at
  ~16 min/question: stopped at **200/500** (partial slice, **77.5%** — knowledge-update 96.4,
  single-session-user 84.4, single-session-assistant 100, single-session-preference 42.1,
  multi-session 61.2, temporal-reasoning 82.0, abstention 100). Not a headline number and not
  merged as one; the full S run stays open.

## [0.8.0] - 2026-12-27

**One-click, self-maintaining release.** Install is one line and nothing has to be scheduled afterwards.

```bash
curl -fsSL https://raw.githubusercontent.com/MrAryavart/atlas-memory/main/install.sh | sh
```

### Added

- **`install.sh`** — finds a usable Python 3.10+, builds a private environment (uv, venv or
  `pip --user` as a last resort), installs, links `atlas`, runs `atlas install`. Verifies the import
  instead of trusting the unrelated same-named PyPI package.
- **`atlas install`** — creates the store in `~/.atlas`, downloads the local embedding model, wires
  itself into every AI client it finds (Claude Desktop, Cursor, VS Code, Windsurf, Zed, Codex CLI)
  over MCP, runs the first maintenance pass. Every edited config is backed up and recorded.
- **`atlas mcp`** — dependency-free MCP stdio server: `atlas_recall`, `atlas_remember`,
  `atlas_observe`, `atlas_get`, `atlas_thoughts`, `atlas_verdict`, `atlas_wiki`, `atlas_review`,
  `atlas_report`, `atlas_status`. Its `initialize` instructions tell the client to recall before
  answering and extract atoms itself after.
- **Self-maintenance** — `atlas_memory/maintenance.py`: the whole pass (decay → relink → conflict
  flagging → review queue → dedup → ANALYZE) runs on a jittered 12 h ± 4 h interval inside
  whichever process opens the store first, on a daemon thread, guarded by a lease row in `meta`,
  and writes its own report to `~/.atlas/reports/`. A failure is recorded and retried.
- **`atlas_memory/curation.py`** — relink, conflict detection and the dedup sweep move into the
  library; the scripts stay as thin wrappers. Nothing is ever deleted.
- `atlas doctor`, `atlas status`, `atlas uninstall [--purge]`, `atlas maintain`, `atlas watch`.
- Tests: 12 suites, **256 checks** (new: `test_maintenance.py`, `test_installer.py`, `test_mcp.py`).

### Changed

- Store default moves to `~/.atlas` (`ATLAS_HOME`); an existing checkout install keeps using
  `data/atlas.db`, so an upgrade never looks like an empty memory.

## [0.7.0] - 2026-12-23

### Changed

- Repository links point at the public home `MrAryavart/atlas-memory`.

## [0.6.0] - 2026-12-23

### Added

- `search(..., explain=True)` and `atlas explain`: per-atom ranking breakdown (`fts_rank`,
  `vec_rank`, `vec_sim`, `rrf`, `importance`, `confidence`, `veracity`, `score`)
- `store.related(atom_id, hops=N)` / `atlas related`: recursive-CTE walk over `edges`
- JSONL portability: `export_jsonl` / `import_jsonl` / `atlas export|import`
- `ATLAS_EMBEDDING_MODEL` / `ATLAS_EMBEDDING_DIM` env vars

### Changed

- Verdicts nudge importance (`used` +0.05 capped 1.0, `outdated` ×0.85)
- 9 test suites, 165 checks

## [0.5.0] - 2026-12-23

### Added

- `atom_sources` evidence table: dedup merges keep every incoming source, union tags, raise
  confidence to max, upgrade veracity to the stronger tag
- README: Privacy and network section

### Changed

- `verdict()` refuses to attach feedback to a recall that never returned the atom
- Confidence-aware ranking: `score *= (0.7 + 0.3 * confidence)`

## [0.4.0] - 2026-12-23

### Added

- `search(mode="hybrid"|"fts"|"vec", feedback=bool)`
- `BENCHMARKS.md` + `scripts/atlas-bench.py` (retrieval ablation + thoughts gate)
- Thoughts gate measurements: 14/20 relevant delivered, 10 correct, 0/20 false positives

### Changed

- Tuned RRF: `k=10`, `RECALL_FTS_WEIGHT=0.35`, `RECALL_VEC_WEIGHT=1.0`

## [0.3.0] - 2026-12-23

### Added

- First public release: atoms with veracity, supersede chains, `merged_into` dedup, full-corpus
  hybrid recall, `recall_log` + verdict + report, proactive thoughts, wiki pages over atoms,
  consolidation scripts
- Dedup guard: similarity is not equivalence (`claims_compatible()`)
- 7 test suites, 139 checks

[Unreleased]: https://github.com/MrAryavart/atlas-memory/compare/v0.9.0...HEAD
[0.9.0]: https://github.com/MrAryavart/atlas-memory/compare/v0.8.0...v0.9.0
[0.8.0]: https://github.com/MrAryavart/atlas-memory/compare/v0.7.0...v0.8.0
[0.7.0]: https://github.com/MrAryavart/atlas-memory/compare/v0.6.0...v0.7.0
[0.6.0]: https://github.com/MrAryavart/atlas-memory/compare/v0.5.0...v0.6.0
[0.5.0]: https://github.com/MrAryavart/atlas-memory/compare/v0.4.0...v0.5.0
[0.4.0]: https://github.com/MrAryavart/atlas-memory/compare/v0.3.0...v0.4.0
[0.3.0]: https://github.com/MrAryavart/atlas-memory/releases/tag/v0.3.0
