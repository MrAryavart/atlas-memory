#!/usr/bin/env python3
"""ATLAS consolidate — the dream cycle.

Runs the non-destructive maintenance passes in the right order and turns
contradictions into review-queue items for a human decision:

  1. relink      atlas-relink.py --days N --write-edges  (related_to, may_conflict)
  2. conflicts   every live may_conflict pair becomes ONE review-queue item
                 quoting both atoms; it is never auto-resolved because which
                 value is right is a human call
  3. dedup       optional: runs atlas-dedup-sweep.py --write when --dedup is given

Nothing is deleted. Conflicts are not rewritten; they are queued for review.

Usage:
    ~/.hermes/scripts/atlas-py ~/.hermes/scripts/atlas-consolidate.py
    ... --days 30 --dedup
"""
from __future__ import annotations

import argparse
import os
import subprocess
import sys
import time

sys.path.insert(0, os.path.expanduser("~/atlas-memory"))

HERE = os.path.dirname(os.path.abspath(__file__))
PY = os.environ.get("ATLAS_PY", sys.executable)


def run(script: str, *args: str) -> int:
    cmd = [PY, os.path.join(HERE, script), *args]
    print("  $", " ".join(cmd))
    return subprocess.call(cmd)


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--days", type=int, default=30)
    ap.add_argument("--dedup", action="store_true", help="also run the dedup sweep (write)")
    args = ap.parse_args()

    from atlas_memory.store import AtlasStore

    print("ATLAS_CONSOLIDATE: step 1/3 relink")
    rc = run("atlas-relink.py", "--days", str(args.days), "--write-edges")
    print("ATLAS_CONSOLIDATE: relink rc=", rc)

    print("ATLAS_CONSOLIDATE: step 2/3 conflicts -> review queue")
    s = AtlasStore().open()
    existing = {
        r["source_ref"]
        for r in s.conn.execute("SELECT source_ref FROM review_queue WHERE status='pending'")
    }
    queued = 0
    for e in s.conn.execute("SELECT from_id, to_id, weight FROM edges WHERE relation='may_conflict'"):
        a = s.conn.execute("SELECT * FROM atoms WHERE id=?", (e["from_id"],)).fetchone()
        b = s.conn.execute("SELECT * FROM atoms WHERE id=?", (e["to_id"],)).fetchone()
        if a is None or b is None or a["merged_into"] or b["merged_into"]:
            continue
        key = f"consolidate:conflict:{e['from_id']}:{e['to_id']}"
        if key in existing:
            continue
        text = (
            f"CONFLICT (unit-bearing values disagree, sim {e['weight']:.2f}): "
            f"[{a['id']}] {a['text']}  VS  [{b['id']}] {b['text']}"
        )
        s.add_review(text=text[:1800], kind="fact", veracity="inferred", confidence=0.5, source_ref=key)
        queued += 1
    print(f"ATLAS_CONSOLIDATE: conflicts queued={queued} pending_total={queued + len(existing)}")
    s.close()

    if args.dedup:
        print("ATLAS_CONSOLIDATE: step 3/3 dedup sweep")
        rc = run("atlas-dedup-sweep.py", "--write")
        print("ATLAS_CONSOLIDATE: dedup rc=", rc)
    else:
        print("ATLAS_CONSOLIDATE: step 3/3 dedup skipped (pass --dedup to run)")

    print("ATLAS_CONSOLIDATE: done", time.strftime("%Y-%m-%dT%H:%M:%S"))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
