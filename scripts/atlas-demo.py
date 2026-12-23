#!/usr/bin/env python3
"""Create a small demo store so you can try ATLAS without an existing memory.

Usage:
    python scripts/atlas-demo.py [--db data/demo.db]

Seeds a handful of fictional atoms (all invented), runs a recall, a thought
check and renders one wiki page. Nothing here touches a real store.
"""
from __future__ import annotations

import argparse
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--db", default=os.path.join("data", "demo.db"))
    args = ap.parse_args()

    os.environ.setdefault("ATLAS_DB_PATH", args.db)
    os.environ.setdefault("ATLAS_MEMORY_DIR", os.path.join("data", "demo-memory"))

    from atlas_memory.store import AtlasStore
    from atlas_memory import thoughts, wiki

    s = AtlasStore().open()
    s.put("Acme's support plan is priced at $99/mo.", kind="fact", veracity="stated",
          source_ref="demo:1", importance=0.8)
    s.put("Acme sends invoices on the 1st of each month.", kind="fact", veracity="stated",
          source_ref="demo:2", importance=0.7)
    s.put("The user prefers plain, direct responses without filler.", kind="preference",
          veracity="stated", source_ref="demo:3", importance=0.9)
    s.put("Widget Works is a demo project used to test the memory pipeline.", kind="fact",
          veracity="tool", source_ref="demo:4", importance=0.5)

    hits = s.search("how much is the support plan")
    print(f"recall: {len(hits)} hits")
    for h in hits:
        print(f"  - {h['text']} [{h['id']}]")

    t = thoughts.consider(s, "how much should we quote for the support plan?")
    print("thought:", t["note"] if t else None)

    a = hits[0]["id"] if hits else ""
    if a:
        s.verdict("used", atom_id=a)

    page = wiki.upsert_page(s, "acme", title="Acme", summary="Demo page.",
                            owners=["demo"], atom_ids=[h["id"] for h in hits],
                            source_ref="demo:wiki")
    path = wiki.render_page(s, "acme")
    print("wiki page:", path)
    print("report:", s.recall_report(days=1))
    s.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
