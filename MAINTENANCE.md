# ATLAS maintenance

Operational notes for the maintenance scripts in `scripts/`. Nothing here adds a
dependency: no graph DB, no hosted service, no cron.

## Order of operations

1. **Backup** with the sqlite3 `backup()` API (a plain `cp` while another process
   holds the file can race the WAL).
2. **`atlas-reembed.py`** — dry run first. Flags atoms where the fresh embedding
   disagrees with the stored one (cos < 0.95). `--write` updates
   `atom_embeddings` + `atoms_vec` and archives the old vectors. Run this before
   any dedup sweep: a collapsed embedding space makes every atom look like a
   duplicate.
3. **`atlas-dedup-sweep.py`** — dry run first, then `--write`. Clusters pairs with
   cosine ≥ 0.92 (union-find), keeps the best atom per cluster, marks the rest
   `merged_into = keeper`. Rows are never deleted; the full loser rows go to an
   archive JSON under `data/dedup-archive/`.
4. **`atlas-consolidate.py --days N`** — runs relink (writes `related_to` and
   `may_conflict` edges), turns each live `may_conflict` pair into one review item
   quoting both atoms, and optionally runs the dedup sweep (`--dedup`).
5. **`atlas-relink.py --days N --write-edges`** — can be run on its own. It only
   ever writes the `edges` table.
6. **`atlas-correct.py`** — after any "no, that's wrong": `--find "topic"` to find
   the atom, `--atom <id> --text "<new fact>" --reason "<why>"` to write a
   superseding atom and append a row to `data/corrections.jsonl`. The ledger is
   the queue of *source documents* still to patch: `--open` lists unpatched ones,
   `--mark-patched <id> --note "..."` closes them.

## Pitfalls

- All scripts honour `ATLAS_DB_PATH`. An exported `ATLAS_DB_PATH` persists in a
  shell session across commands — an earlier `--write` run silently wrote into a
  scratch copy because of exactly that. `unset ATLAS_DB_PATH` (or print it) before
  a live write, then verify the row count in the DB you meant to touch.
- Both `store.py` and the scripts need `sqlite-vec`, `fastembed` and `numpy`.
  Use the same interpreter for every script (the one you installed the deps into).
- `search()`, `_dedup_candidate` and persona selection all skip `merged_into` and
  superseded atoms. Any new query path you add should do the same, or merged
  duplicates will reappear in its results.
- Telemetry (`recall_log`) is written on every `search()`; pass `log=False` for
  internal bookkeeping queries so they do not inflate the funnel.

## Suggested rhythm (no cron — keep it human-irregular)

- **Always:** after any wrong answer, run `atlas-correct.py`.
- **Weekly:** `atlas-correct.py --open` and patch the sources; then
  `atlas-consolidate.py --days 7`.
- **Monthly:** `atlas-relink.py --days 30` (dry run) and read the duplicate-drift
  and conflict counts. If drift climbs, check embedding consistency
  (`atlas-reembed.py` dry run).
