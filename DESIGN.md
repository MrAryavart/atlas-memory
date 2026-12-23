# ATLAS — design

*Local-first memory for agents and the people they work for.*

## 0. What ATLAS is

ATLAS is a local-first memory system for agents and the people they work with. One SQLite
store holds everything the system knows as **atoms** — one claim each, with provenance
(`source_ref`), veracity (`stated | tool | inferred | imported`), confidence, importance,
optional expiry, and a `supersedes` chain so a changed fact replaces rather than contradicts
its old version. Recall is hybrid (FTS5 BM25 + local bge-small embeddings, RRF-fused,
importance-boosted). Everything is offline and free: no hosted service, no API cost, no
network at query time.

The one-line principle the whole design obeys:

> **A claim cannot exist twice in two places, and every claim can be traced to the sentence it
> came from.**

## 1. The layers

ATLAS is one store with four views, not four systems.

```
 writes:  agents (stated/tool/inferred)     humans (stated)     importers (imported)
                        │                        │                    │
                        ▼                        ▼                    ▼
 ┌──────────────────────────────────────────────────────────────────────────────────┐
 │ one store: atoms (claims) · embeddings · edges · supersedes chain · merged_into  │
 └──────────────────────────────────────────────────────────────────────────────────┘
      │                 │                    │                   │
      ▼                 ▼                    ▼                   ▼
  1. RECALL        2. THOUGHTS          3. CONSOLIDATION     4. WIKI
  on request       proactive delivery   dream cycle          shared human view
```

### 1.1 Recall — atoms, hybrid search

`atlas_put` / `atlas_get`. Veracity rules: `stated` = a person said it; `tool` = observed
from output; `inferred` = agent reasoning, lands in the review queue until a human approves;
`imported` = migrated/third-party. Recall hides superseded, merged and expired atoms by
default.

Vector recall uses a cached, L2-normalised numpy matrix over **every** atom (invalidated when
the atoms table's `(count, max rowid, sum rowid)` stamp changes), so recall is exhaustive at
a few thousand atoms in well under a second on a laptop CPU.

### 1.2 Thoughts — memory that speaks up

Recall-on-request fails in long sessions because the prompt is the worst description of what
the agent will need. A thought is a memory pushed at the moment it becomes relevant.

1. **Watch** — the provider's `on_turn_start` receives the turn text.
2. **Recall** — one hybrid search (`source='thoughts'`, logged).
3. **Decide** — a deterministic gate: cosine floor (default 0.62), a per-atom cooldown
   (default 12 h), and a learner: an atom the reader said it already knew twice with zero
   uses is suppressed; one `outdated` verdict suppresses at once.
4. **Speak** — one compact note carrying the atom id and its `source_ref`, prepended to the
   next `prefetch` block (or returned by `atlas_thoughts`).
5. **Hear back** — `atlas_verdict(used | already_knew | all_clear | outdated, atom_id=...)`
   is stored on the recall and folded into `atom_feedback`.

The gate is deterministic and free; a model-backed judge can sit behind the same interface
(`thoughts.consider`) without changing callers.

### 1.3 Consolidation — the dream cycle

`scripts/atlas-consolidate.py` runs the non-destructive maintenance passes in order:

- **relink** — cosine in `[0.70, 0.92)` becomes a `related_to` edge; near-duplicates and
  unit-bearing value conflicts are reported; `may_conflict` edges are written.
- **conflicts → review queue** — each live `may_conflict` pair becomes one review item
  quoting both atoms. Never auto-resolved: which value is right is a human call.
- **dedup sweep** (optional `--dedup`) — cosine ≥ 0.92 pairs cluster via union-find; the best
  atom is kept (pinned > veracity rank > importance > length > oldest), tags are unioned,
  and the rest get `merged_into = keeper` (hidden from recall, never deleted).

Every merge — at write time and in the sweep — is gated by `claims_compatible()`: two
near-identical texts are NOT merged when they disagree on a unit-bearing value (`$99/mo` vs
`$129/mo`, `67%` vs `61%`), or when a negation/temporal marker (`used to`, `no longer`, `not`,
`formerly`, `scheduled to`) appears in only one of them. Semantic similarity is a heuristic
for "looks like a duplicate", not evidence that two claims assert the same thing.

`scripts/atlas-reembed.py` detects and repairs embeddings that disagree with the current
model (fresh-vs-stored cosine < 0.95) — a batch written by a degenerate or older model would
otherwise make semantic recall near-random.

### 1.4 The Wiki — shared by agents and humans

A **view over atoms**, not a second store. Each page is one entity/concept:

```markdown
---
page: acme-pricing
tier: public
owners: [ops]
updated: 2026-01-15
sources: [at_..., at_...]
---

## Facts            ← rendered from atoms; every bullet cites an atom id
- Acme's support plan is $99/mo [at_...]

## Notes            ← prose; edits produce atoms, never overwrite claims
```

- **Read**: markdown files in `memory/wiki/<slug>.md`.
- **Write**: agents propose prose edits (`propose=True`) → review queue (`inferred`); humans
  edit directly (`stated`); every write appends a `wiki_revisions` row.
- **Tiers**: `private` → `fleet` → `public` — a page field today, an enforcement layer later.

## 2. Schema (SQLite)

`atoms` (id, text, kind, veracity, confidence, source_ref, importance, created_at,
updated_at, valid_until, supersedes, merged_into, pinned, tags) · `atoms_fts` (FTS5,
external content) · `atoms_vec` (vec0) · `atom_embeddings` (JSON vectors) · `review_queue` ·
`edges(from_id, to_id, relation, weight)` · `meta` · `recall_log` · `atom_feedback` · `atom_sources` (every independent source supporting an atom) ·
`wiki_pages` · `wiki_revisions` · `thought_log`.

## 3. Telemetry — is memory useful?

Every `search()` writes a `recall_log` row (timestamp, query, source, result ids, latency).
Verdicts attach to a recall and update `atom_feedback`. `recall_report(days)` returns
volume, latency p50/p95, verdict mix and the most useful atoms; `thoughts.funnel(days)`
returns checks → delivered → verdicts → precision.

## 4. Build order

| Phase | What | Exit criterion |
|---|---|---|
| 0 | Substrate: full-corpus vector index, dedup/merge column, re-embed repair | 100% vector coverage; duplicates folded; tests green |
| 1 | Telemetry: `recall_log`, verdict, report | every recall logged; verdict stored |
| 2 | Thoughts: consider gate, provider hook, tool, funnel | a thought delivered; funnel visible |
| 3 | Consolidation: relink, conflict review queue, dedup sweep | conflicts queued for review, none auto-resolved |
| 4 | Wiki: pages over atoms, revisions, review-gated edits, render | pages rendered with atom citations |
| 5 | Tiers & sharing: fleet/public write rules, per-tier validators | tiers enforced |
| 6 | Ship: repo, packaging, benchmark, docs | clean-box install works; numbers published |

## 5. Non-goals

- No hosted SaaS, no embeddings API in the default path (local fastembed stays the default;
  remote embedders are an opt-in adapter).
- No graph database. Edges are a table.
- No fixed-cron scheduling. Maintenance is opportunistic or on demand.
- No second store for the wiki or the fleet. One store, views on top.
