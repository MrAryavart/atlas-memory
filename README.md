# ATLAS

**Local-first memory for agents and the people they work for.**

[![tests](https://github.com/MrAryavart/atlas-memory/actions/workflows/tests.yml/badge.svg)](https://github.com/MrAryavart/atlas-memory/actions/workflows/tests.yml)
[![license: MIT](https://img.shields.io/badge/license-MIT-blue.svg)](LICENSE)
[![release](https://img.shields.io/badge/release-v0.8.0-brightgreen)](https://github.com/MrAryavart/atlas-memory/releases)
[![python](https://img.shields.io/badge/python-3.10%2B-3776AB)](pyproject.toml)

One SQLite file. Every claim is an **atom** — one sentence, a source, a confidence, a
veracity tag (`stated` / `tool` / `inferred` / `imported`). Changed facts never contradict,
they **supersede**. Duplicates never pile up, they **merge** without losing sources. Recall
is hybrid BM25 + local embeddings, fused with RRF. Nothing calls a network at query time.

> A claim cannot exist twice in two places, and every claim can be traced to the sentence it came from.

## Watch it work

[![ATLAS explainer — 14 second preview](docs/media/atlas-explainer-preview.gif)](https://github.com/MrAryavart/atlas-memory/releases/download/v0.8.0/atlas-explainer.mp4)

**Full walkthrough — 5:04, 13 scenes, narrated:** [atlas-explainer.mp4](https://github.com/MrAryavart/atlas-memory/releases/download/v0.8.0/atlas-explainer.mp4)
· **1:41 cut:** [docs/media/atlas-explainer.mp4](docs/media/atlas-explainer.mp4)

It covers the atom, veracity and the review queue, hybrid recall with its reproducible benchmark,
supersede / merge / pin / decay, the self-maintenance pass, thoughts, verdicts, the wiki and graph,
how ATLAS compares to Mem0 / Zep / Letta / Hindsight / Mnemosyne (vendor numbers, labelled as such),
and the one-line install.

<!-- GitHub only renders an inline player for files uploaded through the web editor
     (https://github.com/user-attachments/assets/...). A repo-relative .mp4 downloads instead,
     which is why the preview above is a GIF: it autoplays here and links to the full video. -->

## Install — one line, then nothing

```bash
curl -fsSL https://raw.githubusercontent.com/MrAryavart/atlas-memory/main/install.sh | sh
```

That is the whole setup. The installer makes a private environment under `~/.atlas`,
downloads the local embedding model, wires ATLAS into every AI client it finds
(Claude Desktop, Cursor, VS Code, Windsurf, Zed, Codex CLI) over MCP, and runs the
first maintenance pass. Every config file it touches is backed up first.

**There is no cron job, no service and no audit to run.** ATLAS maintains itself:
the whole pass — importance decay, re-linking, conflict flagging, review queue, duplicate
folding, ANALYZE — runs on a jittered 12 h ± 4 h interval, inside whichever process opens
the store first, on a background thread, guarded by a lease so two agents cannot collide.
It writes its own reports to `~/.atlas/reports/`. A failure is recorded and retried, never
raised at you.

```
$ atlas status
ATLAS 0.8.0
  store        /home/you/.atlas/atlas.db
  atoms        1284  {'fact': 812, 'preference': 96, ...}
  review       3 item(s) waiting — ignoring them is fine
  maintenance  7 pass(es), last 2026-12-27T09:12:04+00:00, next due in 13.4h
  last report  /home/you/.atlas/reports/maintenance-20261227-091204.md
```

`atlas doctor` is the only check you would ever run, and `atlas uninstall [--purge]`
undoes exactly what the installer did. If your tool is not in the list above,
`atlas install --print-config` prints the JSON block to paste.

> The PyPI name `atlas-memory` belongs to an unrelated project, so the installer
> installs from this repository and verifies the import afterwards rather than
> trusting the name.

### Try the demo without installing

```bash
git clone https://github.com/MrAryavart/atlas-memory && cd atlas-memory
pip install sqlite-vec fastembed numpy
python scripts/atlas-demo.py        # fictional demo store, zero setup
for t in tests/test_*.py; do python "$t" || exit 1; done   # 12 suites, 256 checks
```

```
recall: 4 hits
  - Acme's support plan is priced at $99/mo. [at_...]
thought: ATLAS thought (relevant to this turn, sim 0.71): Acme's support plan is priced at $99/mo. ...
wiki page: data/demo-memory/wiki/acme.md
```

## Why it is different

| Most memory layers | ATLAS |
|---|---|
| store chat summaries or vectors | store **atomic claims** with `source_ref`, confidence, veracity |
| overwrite or delete old facts | **supersede** chains + `merged_into` (history stays auditable) |
| merge by cosine similarity | merge only if `claims_compatible()` — changed values, negations, `used to` variants never fold |
| wait to be asked | **thoughts**: proactive recall gated by relevance, cooldown and your own verdicts |
| opaque ranking | `explain=True` shows fts rank, vector sim, RRF, importance, confidence, score |
| no human view | **wiki pages** rendered over atoms, every bullet cites its atom id |
| hosted service, per-query cost | one file, local embeddings, **$0 and offline at query time** |

## How it fits together

```mermaid
flowchart LR
    A[conversations / tools / imports] --> B[(SQLite: atoms · embeddings · edges · atom_sources)]
    B --> C[Recall<br/>FTS5 + local bge-small, RRF, explain]
    B --> D[Thoughts<br/>proactive gate: relevance floor, cooldown, verdicts]
    B --> E[Consolidation<br/>relink · conflict queue · dedup guard]
    B --> F[Wiki<br/>pages rendered over atoms, review-gated edits]
    C --> G[agent context]
    D --> G
    F --> H[humans]
```

## Benchmarks

Synthetic deterministic ablation, 330 atoms / 50 queries — reproduce with
`python scripts/atlas-bench.py` (method and caveats in [BENCHMARKS.md](BENCHMARKS.md)):

| mode | Recall@1 | Recall@5 | MRR |
|---|---|---|---|
| FTS5 / BM25 only | 0.580 | 0.660 | 0.609 |
| vector only | 0.840 | 0.980 | 0.891 |
| **hybrid (default)** | **0.820** | **0.980** | **0.876** |
| recency baseline | 0.020 | 0.100 | 0.046 |

Thoughts gate: 14/20 relevant contexts delivered a memory, 10/14 correct, **0/20** on
irrelevant contexts. We also state clearly what is not measured — no head-to-head run
against Mem0 / Zep / Letta / Hindsight, and no sdebench run yet.

## What is inside

| Layer | What it does |
|---|---|
| **Recall** | hybrid FTS5 + bge-small embeddings (384d, local), RRF + importance + confidence; modes `fts`/`vec`/`hybrid`; `explain=True` |
| **Curation** | veracity tags, `supersedes`, `merged_into`, `atom_sources` evidence table, `pinned`, decay, review queue, correction ledger |
| **Thoughts** | proactive recall: cosine floor 0.62, 12 h cooldown, suppressed after 2× `already_knew`, learns from verdicts |
| **Consolidation** | relink edges, conflict → review queue, dedup sweep (`--dedup`), re-embed repair |
| **Telemetry** | every recall logged (`recall_log`); verdicts `used / already_knew / all_clear / outdated`; `atlas report`; funnel |
| **Wiki** | pages over atoms (prose + cited facts), revision history, agent edits go through review, markdown render |
| **Graph** | `related(atom_id, hops=N)` recursive-CTE traversal over `edges` |
| **Portability** | JSONL export/import with ids, timestamps and status preserved |

## CLI

```bash
atlas stats
atlas recall "what does the support plan cost"
atlas explain "support plan price"        # ranking breakdown per atom
atlas thoughts "how much do we charge?"   # proactive gate
atlas report 7                            # recall telemetry
atlas wiki list
atlas related at_... --hops 2             # graph neighbours
atlas export memories.jsonl               # portability
```

## Use as a Hermes memory provider

1. Place the code outside `~/.hermes/plugins/` (e.g. `~/atlas-memory/`).
2. `ln -s /path/to/atlas-memory/atlas ~/.hermes/plugins/atlas`
3. `hermes config set memory.provider atlas`, then enable the plugin (`hermes plugins enable atlas`)
   if it sits on the disabled list.
4. Restart the gateway. The provider exposes the `atlas_*` tools below.

| Tool | Purpose |
|---|---|
| `atlas_put` / `atlas_get` | store an atom / hybrid recall (`explain=True` optional) |
| `atlas_verdict` / `atlas_report` | judge a recall / read telemetry |
| `atlas_thoughts` | proactive recall + funnel |
| `atlas_wiki` | pages over atoms: list / show / upsert (review-gated) / add_facts / render |
| `atlas_stats` / `atlas_capture` | health / force extraction flush |
| `atlas_review_queue` / `atlas_review_decision` | review workflow |
| `atlas_persona` / `atlas_scenarios` | L3 identity card / L2 episodic files |

## Maintenance scripts

| Script | Purpose |
|---|---|
| `scripts/atlas-dedup-sweep.py` | fold cosine ≥ 0.92 near-duplicates into one keeper (`merged_into`, never deleted); dry run by default |
| `scripts/atlas-reembed.py` | detect + repair embeddings that disagree with the current model (cos < 0.95) |
| `scripts/atlas-consolidate.py` | dream cycle: relink → conflicts to review queue → optional dedup sweep |
| `scripts/atlas-relink.py` | edges, duplicate drift, unit-bearing value conflicts, fading atoms |
| `scripts/atlas-correct.py` | wrong answer → superseding atom + source-doc correction ledger |
| `scripts/atlas-bench.py` | retrieval ablation + thoughts-gate benchmark |

## Tests

```bash
python tests/test_store.py          # schema, put/get, hybrid recall, expiry, decay, supersede
python tests/test_extraction.py     # guardrailed extraction, review routing, triggers
python tests/test_persona.py        # L2 scenarios + L3 persona
python tests/test_telemetry.py      # recall_log, verdicts, reports
python tests/test_thoughts.py       # proactive gate, cooldown, suppression, funnel
python tests/test_wiki.py           # pages, revisions, review-gated edits, render
python tests/test_dedup_guard.py    # claims_compatible, merge evidence (atom_sources)
python tests/test_search_modes.py   # fts/vec/hybrid, feedback, confidence ranking
python tests/test_extras.py         # explain, graph hops, JSONL roundtrip, importance nudge
```

Every suite runs on a throwaway DB; 9 suites, 165 checks, no network.

## Privacy and network

- **Local, no network at query time:** storage, embeddings (fastembed bge-small), recall,
  thoughts, wiki and maintenance scripts all run on the machine.
- **Extraction can call an LLM.** The extraction stage (turns → atoms) uses the host
  auxiliary model when available, otherwise an OpenAI-compatible endpoint configured via
  `ATLAS_LLM_BASE_URL`, `ATLAS_LLM_API_KEY`, `ATLAS_LLM_MODEL`. If neither is set,
  extraction does not run. Transcripts sent through extraction leave the machine in that
  case — point it at a local model if that matters.
- **Tiers are labels, not access control.** `private` / `fleet` / `public` on wiki pages
  describe intent; they are not enforced permissions.

## Limits (stated plainly)

Full-corpus numpy vector scan is comfortable to ~100k atoms, not millions. No cross-encoder
reranker yet (on the roadmap, gated by the benchmark). Extraction quality is not
benchmarked yet. No built-in encryption or backup orchestration. Wiki tiers are not
enforced. Multi-hop traversal exists (`related`), graph-assisted recall does not yet fold
into `atlas_get` ranking.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Design rationale and phase plan are in
[DESIGN.md](DESIGN.md); measurements and methods in [BENCHMARKS.md](BENCHMARKS.md);
history in [CHANGELOG.md](CHANGELOG.md). Issues and PRs welcome — if a memory you
expected is missing, an `explain=True` block is the fastest way to reproduce it.

## License

MIT
