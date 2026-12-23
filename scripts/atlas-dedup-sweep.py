#!/usr/bin/env python3
"""ATLAS dedup sweep — fold near-duplicate atoms into one keeper.

Finds pairs of live atoms whose embeddings have cosine >= threshold (default
config.DEDUP_SIM_THRESHOLD = 0.92), clusters them (union-find), and folds each
cluster into a keeper:

  - keeper: pinned first, then veracity rank (stated > tool > imported > inferred),
    then importance, then longer text, then oldest
  - keeper importance = max(importance of cluster), pinned = any pinned,
    tags = union of tags, updated_at = max(updated_at of cluster)
  - every loser gets merged_into = keeper.id (hidden from recall, row kept:
    provenance is never deleted; full loser rows are also dumped to the archive)

Dry run by default. --write applies in one transaction.
Nothing is ever deleted. Superseded / already-merged / expired atoms are skipped.

Usage:
    ~/.hermes/scripts/atlas-py ~/.hermes/scripts/atlas-dedup-sweep.py           # dry run
    ~/.hermes/scripts/atlas-py ~/.hermes/scripts/atlas-dedup-sweep.py --write
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.expanduser("~/atlas-memory"))

VERACITY_RANK = {"stated": 4, "tool": 3, "imported": 2, "inferred": 1}


class UnionFind:
    def __init__(self):
        self.p = {}

    def find(self, x):
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a, b):
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def keeper_key(row):
    tags = json.loads(row["tags"] or "[]")
    return (
        int(row["pinned"] or 0),
        VERACITY_RANK.get(row["veracity"], 0),
        float(row["importance"] or 0),
        len(row["text"] or ""),
        -int(row["rowid"]),  # older wins ties
        len(tags),
    )


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true", help="apply (default dry run)")
    ap.add_argument("--threshold", type=float, default=None)
    ap.add_argument("--archive-dir", default=os.path.expanduser("~/atlas-memory/data/dedup-archive"))
    args = ap.parse_args()

    import numpy as np
    from atlas_memory import config
    from atlas_memory.store import AtlasStore, claims_compatible

    threshold = args.threshold or config.DEDUP_SIM_THRESHOLD
    store = AtlasStore().open()
    print(f"ATLAS_DEDUP: db={store.db_path} threshold={threshold} mode={'WRITE' if args.write else 'dry-run'}")

    ids, mat = store._vector_index()
    st = store._data_stamp()
    print(f"ATLAS_DEDUP: atoms={st[0]} indexed={len(ids)}")

    rows = {
        r["id"]: dict(r)
        for r in store.conn.execute(
            "SELECT rowid, * FROM atoms WHERE supersedes IS NULL AND merged_into IS NULL"
        )
    }
    hidden = {
        r["id"]
        for r in store.conn.execute("SELECT id FROM atoms WHERE supersedes IS NOT NULL OR merged_into IS NOT NULL")
    }
    live_idx = [i for i, aid in enumerate(ids) if aid in rows]
    sub = mat[live_idx]
    live_ids = [ids[i] for i in live_idx]
    n = len(live_ids)

    uf = UnionFind()
    n_pairs = 0
    skipped_incompatible = 0
    if n:
        sims = sub @ sub.T
        np.fill_diagonal(sims, 0.0)
        ii, jj = np.where(np.triu(sims, 1) >= threshold)
        text_of = {aid: rows[aid]["text"] for aid in live_ids}
        for a, b in zip(ii.tolist(), jj.tolist()):
            # semantic similarity is not factual equivalence: never fold a
            # changed price/negation/temporal variant into its near-identical twin
            if not claims_compatible(text_of[live_ids[a]], text_of[live_ids[b]]):
                skipped_incompatible += 1
                continue
            uf.union(live_ids[a], live_ids[b])
            n_pairs += 1
    print(f"ATLAS_DEDUP: live={n} pairs>=threshold={n_pairs} skipped_incompatible={skipped_incompatible}")

    clusters = {}
    for aid in live_ids:
        root = uf.find(aid)
        clusters.setdefault(root, []).append(aid)
    clusters = {k: v for k, v in clusters.items() if len(v) > 1}
    print(f"ATLAS_DEDUP: clusters={len(clusters)} atoms_to_fold={sum(len(v)-1 for v in clusters.values())}")

    plan = []  # (keeper_id, [loser_ids])
    for members in clusters.values():
        ms = sorted(members, key=lambda a: keeper_key(rows[a]), reverse=True)
        plan.append((ms[0], ms[1:]))

    for keeper, losers in plan[:15]:
        k = rows[keeper]
        print(f"  keeper [{keeper}] {k['kind']}/{k['veracity']} imp={k['importance']} :: {k['text'][:90]}")
        for l in losers[:3]:
            print(f"    ← [{l}] imp={rows[l]['importance']} :: {rows[l]['text'][:90]}")
    if len(plan) > 15:
        print(f"  ... and {len(plan)-15} more clusters")

    if not args.write:
        print("ATLAS_DEDUP: dry run — nothing written. Re-run with --write to apply.")
        store.close()
        return 0

    archive_dir = Path(args.archive_dir)
    archive_dir.mkdir(parents=True, exist_ok=True)
    archive_path = archive_dir / f"sweep-{time.strftime('%Y%m%d-%H%M%S')}.json"
    dump = {"threshold": threshold, "clusters": []}
    for keeper, losers in plan:
        dump["clusters"].append({"keeper": rows[keeper], "losers": [rows[l] for l in losers]})
    archive_path.write_text(json.dumps(dump, indent=1, default=str))
    print(f"ATLAS_DEDUP: archive={archive_path}")

    now = time.strftime("%Y-%m-%dT%H:%M:%S+00:00", time.gmtime())
    folded = 0
    try:
        store.conn.execute("BEGIN")
        for keeper, losers in plan:
            k = rows[keeper]
            imp = max([float(k["importance"])] + [float(rows[l]["importance"]) for l in losers])
            pinned = max([int(k["pinned"] or 0)] + [int(rows[l]["pinned"] or 0) for l in losers])
            updated = max([k["updated_at"]] + [rows[l]["updated_at"] for l in losers])
            tags = []
            for a in [keeper] + losers:
                for t in json.loads(rows[a]["tags"] or "[]"):
                    if t not in tags:
                        tags.append(t)
            store.conn.execute(
                "UPDATE atoms SET importance=?, pinned=?, updated_at=?, tags=? WHERE id=?",
                (imp, pinned, updated, json.dumps(tags), keeper),
            )
            for l in losers:
                store.conn.execute(
                    "UPDATE atoms SET merged_into=?, updated_at=? WHERE id=?",
                    (keeper, now, l),
                )
                folded += 1
        store.conn.commit()
    except Exception:
        store.conn.rollback()
        raise

    st2 = store._data_stamp()
    hidden2 = store.conn.execute(
        "SELECT COUNT(*) c FROM atoms WHERE merged_into IS NOT NULL"
    ).fetchone()["c"]
    print(f"ATLAS_DEDUP: folded={folded} merged_total={hidden2} atoms_total={st2[0]}")
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
