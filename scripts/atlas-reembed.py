#!/usr/bin/env python3
"""ATLAS re-embed repair — fix embeddings that were written by a collapsed model.

Discovery (2026-12-23): every atom in the 2026-08 cohort (n=1,927, the Mnemosyne
migration) carries a degenerate embedding — 96% of pairs inside it have cosine
>= 0.97, median 0.51 vs 0.47 for healthy cohorts, and a fresh embed of the same
text only agrees at cos ~0.6. Effect: semantic recall over those atoms is
near-random and dedup merged unrelated facts.

Repair: re-embed every atom with the current model (bge-small-en-v1.5) and
rewrite atom_embeddings + atoms_vec where the stored vector disagrees with the
fresh one (cos < 0.95). Atoms already consistent (cos >= 0.95) are left alone.

Dry run by default. --write applies in one transaction. Archive of old vectors
is written before the update.

Usage:
    ~/.hermes/scripts/atlas-py ~/.hermes/scripts/atlas-reembed.py
    ~/.hermes/scripts/atlas-py ~/.hermes/scripts/atlas-reembed.py --write
"""
from __future__ import annotations

import argparse
import json
import os
import sys
import time
from pathlib import Path

sys.path.insert(0, os.path.expanduser("~/atlas-memory"))

import numpy as np


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--write", action="store_true")
    ap.add_argument("--threshold", type=float, default=0.95)
    ap.add_argument("--archive-dir", default=os.path.expanduser("~/atlas-memory/data/reembed-archive"))
    args = ap.parse_args()

    from atlas_memory.embedding import get_embedder
    from atlas_memory.store import AtlasStore

    store = AtlasStore().open()
    rows = store.conn.execute(
        "SELECT a.id, a.text, a.created_at, a.rowid AS rid, e.embedding AS emb "
        "FROM atoms a LEFT JOIN atom_embeddings e ON e.atom_id = a.id ORDER BY a.rowid"
    ).fetchall()
    print(f"ATLAS_REEMBED: db={store.db_path} atoms={len(rows)} mode={'WRITE' if args.write else 'dry-run'}")

    emb_model = get_embedder()
    t0 = time.time()
    fresh = []
    B = 64
    texts = [r["text"] for r in rows]
    for i in range(0, len(texts), B):
        batch = texts[i:i + B]
        fresh.extend([[float(x) for x in v] for v in emb_model.embed(batch)])
    print(f"ATLAS_REEMBED: embedded={len(fresh)} in {time.time()-t0:.1f}s")

    flagged, ok, missing = [], 0, 0
    by_month = {}
    for r, f in zip(rows, fresh):
        fv = np.asarray(f, dtype=np.float32)
        fn = float(np.linalg.norm(fv)) or 1.0
        fv = fv / fn
        if r["emb"] is None:
            missing += 1
            flagged.append((r, f))
            continue
        sv = np.asarray(json.loads(r["emb"]), dtype=np.float32)
        sn = float(np.linalg.norm(sv)) or 1.0
        cos = float(fv @ (sv / sn))
        if cos < args.threshold:
            flagged.append((r, f, cos))
            m = (r["created_at"] or "")[:7]
            by_month[m] = by_month.get(m, 0) + 1
        else:
            ok += 1
    print(f"ATLAS_REEMBED: ok={ok} corrupt_or_missing={len(flagged)} by_month={by_month}")

    if not args.write:
        print("ATLAS_REEMBED: dry run — nothing written.")
        store.close()
        return 0
    if not flagged:
        print("ATLAS_REEMBED: nothing to repair.")
        store.close()
        return 0

    arch_dir = Path(args.archive_dir)
    arch_dir.mkdir(parents=True, exist_ok=True)
    arch = arch_dir / f"reembed-{time.strftime('%Y%m%d-%H%M%S')}.json"
    arch.write_text(json.dumps([{"id": r["id"], "created_at": r["created_at"], "old": r["emb"]} for r in rows
                                if r["emb"] is not None and r["id"] in {f[0]["id"] for f in flagged}], indent=0)[:50_000_000])
    print(f"ATLAS_REEMBED: archive={arch}")

    t0 = time.time()
    try:
        store.conn.execute("BEGIN")
        for item in flagged:
            r, f = item[0], item[1]
            payload = json.dumps([float(x) for x in f])
            store.conn.execute(
                "INSERT OR REPLACE INTO atom_embeddings(atom_id, embedding) VALUES (?, ?)",
                (r["id"], payload),
            )
            store.conn.execute("DELETE FROM atoms_vec WHERE rowid = ?", (r["rid"],))
            store.conn.execute(
                "INSERT INTO atoms_vec(rowid, embedding) VALUES (?, ?)", (r["rid"], payload)
            )
        store.conn.commit()
    except Exception:
        store.conn.rollback()
        raise
    print(f"ATLAS_REEMBED: repaired={len(flagged)} in {time.time()-t0:.1f}s")

    # verify: pairwise similarity of the repaired set should no longer be collapsed
    ids = [r["id"] for r in rows]
    store._matrix = None
    ids2, mat = store._vector_index()
    bad = 0
    for item in flagged[:60]:
        i = ids2.index(item[0]["id"])
        sims = mat @ mat[i]
        sims[i] = 0
        if float((sims >= 0.95).mean()) > 0.2:
            bad += 1
    print(f"ATLAS_REEMBED: verify collapsed_after={bad}/60")
    st = store.conn.execute(
        "SELECT COUNT(*) c FROM atoms a JOIN atom_embeddings e ON e.atom_id=a.id"
    ).fetchone()["c"]
    print(f"ATLAS_REEMBED: embedded_rows={st} atoms={len(rows)}")
    store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
