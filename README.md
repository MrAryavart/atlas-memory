# ATLAS — local-first memory for agents and the people they work for

One SQLite store. Every claim is an **atom**: one sentence, a source, a
confidence, and a veracity tag — `stated` (a person said it), `tool` (observed
from output), `inferred` (agent reasoning, sits in a review queue), `imported`.
Changed facts never contradict; they **supersede**. Duplicates never pile up;
they **merge**. Recall is hybrid BM25 + local embeddings, fused with RRF.

No hosted service, no API cost, no network at query time.

> A claim cannot exist twice in two places, and every claim can be traced to
> the sentence it came from.

## What it does

| Layer | What | How |
|---|---|---|
| **Recall** | relevant atoms for a query | hybrid FTS5 + local fastembed (bge-small, 384d), full-corpus, RRF + importance |
| **Curation** | honesty + freshness | veracity tags, `supersedes` chains, `merged_into` dedup, `pinned`, decay, review queue, correction ledger |
| **Telemetry** | is memory actually useful | every recall logged in `recall_log`; verdicts (`used / already_knew / all_clear / outdated`) folded into `atom_feedback` |
| **Thoughts** | memory that speaks up | proactive recall: relevance floor, cooldown, learns from verdicts |
| **Wiki** | shared by agents and humans | pages rendered over atoms; every fact cites its atom id; agent edits go through review |
| **Consolidation** | dream cycle | dedup sweep + relink (edges, duplicate drift, value conflicts) |

## Tools exposed to the agent

| Tool | Purpose |
|---|---|
| `atlas_put` | Store one atom (veracity-tagged) |
| `atlas_get` | Hybrid recall (FTS + vector + importance, RRF-fused), full-corpus |
| `atlas_verdict` | Judge a recall: `used` / `already_knew` / `all_clear` / `outdated` |
| `atlas_report` | Recall telemetry: volume, latency, verdict mix, top atoms |
| `atlas_thoughts` | Proactive recall: one gated thought for the current context, plus the funnel |
| `atlas_wiki` | Shared pages over atoms: list / show / upsert (review-gated) / add_facts / render |
| `atlas_stats` | Store health: atoms / FTS / vector counts, kind & veracity breakdown |
| `atlas_capture` | Force-flush the current session buffer through extraction |
| `atlas_review_queue` | List items awaiting human review |
| `atlas_review_decision` | Approve (promote to atom) or reject a review item |
| `atlas_persona` | Read or rebuild the L3 persona |
| `atlas_scenarios` | List L2 scenario files |

## Quickstart

```bash
pip install sqlite-vec fastembed numpy
# or, from a checkout:
pip install -e . --no-deps

python scripts/atlas-demo.py   # fictional demo store, no setup needed
atlas stats
atlas recall "what does the support plan cost"
atlas report 7
atlas wiki list
```

Python:

```python
from atlas_memory.store import AtlasStore

s = AtlasStore().open()
s.put("The support plan is priced at $99/mo.", kind="fact",
      veracity="stated", source_ref="session:2026-12-23", importance=0.8)

hits = s.search("support plan price")
s.verdict("used", atom_id=hits[0]["id"])

from atlas_memory import thoughts, wiki
print(thoughts.consider(s, "how much do we charge for support?"))
```

Defaults: the DB lives at `data/atlas.db` inside the checkout and the rendered
memory (persona, scenarios, wiki markdown) under `memory/`. Override with
`ATLAS_DB_PATH` and `ATLAS_MEMORY_DIR`.

## Maintenance scripts

| Script | Purpose |
|---|---|
| `scripts/atlas-dedup-sweep.py` | fold near-duplicate atoms (cosine ≥ 0.92) into one keeper; losers marked `merged_into`, never deleted. Dry run by default. |
| `scripts/atlas-reembed.py` | detect and repair embeddings written by a degenerate/older model (fresh-vs-stored cosine < 0.95) |
| `scripts/atlas-consolidate.py` | dream cycle: relink → conflicts to review queue → optional dedup sweep |
| `scripts/atlas-correct.py` | wrong answer → superseding atom + correction ledger of source docs to patch |
| `scripts/atlas-relink.py` | edges, duplicate drift, unit-bearing value conflicts, fading atoms |
| `scripts/atlas-bench.py` | retrieval ablation (FTS vs vector vs hybrid) + thoughts-gate benchmark |

Run them with the same Python that has the dependencies installed, e.g.
`python scripts/atlas-dedup-sweep.py` (dry run) then `--write`.

## Tests

```bash
python tests/test_store.py
python tests/test_extraction.py
python tests/test_persona.py
python tests/test_telemetry.py
python tests/test_thoughts.py
python tests/test_wiki.py
python tests/test_dedup_guard.py
python tests/test_search_modes.py
python tests/test_extras.py
```

Every suite uses a throwaway DB and never touches a live store.

## Using it as a Hermes memory provider

1. Place the code anywhere outside `~/.hermes/plugins/` (e.g. `~/atlas-memory/`).
2. Symlink the bridge: `ln -s /path/to/atlas-memory/atlas ~/.hermes/plugins/atlas`.
3. In `~/.hermes/config.yaml` set `memory.provider: atlas`.
4. Restart the Hermes gateway from a shell outside the running gateway.

The provider only loads when `memory.provider: atlas` is set.

## Layout

```
atlas_memory/
├── __init__.py     # AtlasMemoryProvider (Hermes MemoryProvider ABC) + register()
├── config.py       # paths, budgets, defaults
├── store.py        # SQLite schema: atoms + FTS5 + vec0 + telemetry + wiki/thoughts tables
├── embedding.py    # fastembed wrapper (bge-small-en-v1.5, 384d, local)
├── wiki.py         # pages over atoms: render, revisions, review-gated edits
├── thoughts.py     # proactive recall: consider gate, funnel
├── tools.py        # tool schemas + handlers (atlas_put, atlas_get, atlas_wiki, ...)
scripts/            # maintenance: dedup-sweep, reembed, consolidate, relink, correct
tests/              # 9 self-contained test scripts (throwaway DB each)
```

## Privacy and network

- **Local, no network at query time:** storage (SQLite), embeddings (fastembed
  bge-small), recall, thoughts, the wiki and all maintenance scripts run on the
  machine. No hosted service, no API key needed to recall.
- **Extraction can call an LLM.** The extraction stage (turn -> atoms) uses the
  Hermes host auxiliary model when available, otherwise it POSTs the transcript
  to an OpenAI-compatible endpoint you configure via `ATLAS_LLM_BASE_URL`,
  `ATLAS_LLM_API_KEY`, `ATLAS_LLM_MODEL`. If neither is set, extraction does
  not run. Conversation content sent for extraction leaves the machine in that
  case — configure a local model if that matters to you.
- **Tiers are labels, not access control.** `private` / `fleet` / `public` on
  wiki pages describe intent; they are not enforced permissions.

## Benchmarks

See [`BENCHMARKS.md`](BENCHMARKS.md) — retrieval ablation, RRF tuning, and the
proactive-thoughts gate; reproduce with `python scripts/atlas-bench.py`.

## Design

See [`DESIGN.md`](DESIGN.md) for the architecture, the measured gaps against
the state of the art (including proactive "Thoughts"-style delivery), and the
build order.

## License

MIT
