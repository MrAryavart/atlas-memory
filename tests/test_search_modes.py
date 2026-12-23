"""ATLAS search modes verification (ablation switches).

Run:  ~/.hermes/scripts/atlas-py tests/test_search_modes.py
Uses a fresh throwaway DB — never the live system.
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from atlas_memory.store import AtlasStore  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name} {detail}")


def main():
    print("ATLAS search modes verification")
    print("=" * 60)
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "t.db")
        os.environ["ATLAS_DB_PATH"] = db
        s = AtlasStore(db_path=db).open()

        gold = s.put("The support team answers tickets within four business hours.",
                     kind="fact", veracity="stated", source_ref="t:1", importance=0.6)
        s.put("The warehouse tracks sorted batches for the east depot and keeps them for 60 days.",
              kind="fact", veracity="tool", source_ref="t:2", importance=0.5)
        s.put("Office parking permits cost $30 per quarter for staff.",
              kind="fact", veracity="stated", source_ref="t:3", importance=0.6)

        print("\n1. lexical query (mode switches)")
        fts = s.search("support ticket response", limit=3, mode="fts", log=False)
        check("fts mode returns keyword hit", any(h["id"] == gold["id"] for h in fts), str([h["text"][:30] for h in fts]))
        vec = s.search("support ticket response", limit=3, mode="vec", log=False)
        check("vec mode returns results", len(vec) > 0)
        hyb = s.search("support ticket response", limit=3, mode="hybrid", log=False)
        check("hybrid mode returns the gold atom top-3", any(h["id"] == gold["id"] for h in hyb))

        print("\n2. paraphrase query (no keyword overlap — vector path only)")
        para = s.search("how fast does help reply", limit=3, mode="vec", log=False)
        check("vec mode finds paraphrase", any(h["id"] == gold["id"] for h in para),
              str([h["text"][:40] for h in para]))
        fts_para = s.search("how fast does help reply", limit=3, mode="fts", log=False)
        check("fts mode cannot find pure paraphrase", not any(h["id"] == gold["id"] for h in fts_para),
              str([h["text"][:40] for h in fts_para]))

        print("\n3. validation + feedback switch")
        try:
            s.search("x", mode="nope", log=False)
            check("invalid mode rejected", False)
        except ValueError:
            check("invalid mode rejected", True)
        with_fb = s.search("support ticket response", limit=3, mode="hybrid", feedback=True, log=False)
        check("feedback=True works", len(with_fb) > 0)

        print("\n4. confidence-aware ranking")
        s.put("The office opens at 9am.", kind="fact", veracity="inferred", confidence=0.30,
              source_ref="t:5", importance=0.5, dedup=False)
        hi = s.put("The office opens at 9am sharp.", kind="fact", veracity="stated",
                   confidence=0.95, source_ref="t:6", importance=0.5, dedup=False)
        ranked = s.search("when does the office open", limit=3, mode="hybrid", log=False)
        check("higher-confidence atom ranks above low-confidence near-twin",
              ranked and ranked[0]["id"] == hi["id"], str([(r["text"][:30], r["confidence"]) for r in ranked]))
        s.close()

    print("=" * 60)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
