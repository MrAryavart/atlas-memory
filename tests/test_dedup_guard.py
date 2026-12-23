"""ATLAS dedup guard verification: semantic similarity is not factual equivalence.

Run:  ~/.hermes/scripts/atlas-py tests/test_dedup_guard.py
Uses a fresh throwaway DB — never the live system.
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from atlas_memory.store import AtlasStore, claims_compatible  # noqa: E402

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
    print("ATLAS dedup guard verification")
    print("=" * 60)

    print("\n1. claims_compatible")
    check("identical texts compatible", claims_compatible("Plan costs $99/mo.", "Plan costs $99/mo."))
    check("paraphrase compatible", claims_compatible("Plan costs $99 per month.", "The plan's price is $99 a month."))
    check("different price incompatible", not claims_compatible("Plan costs $99/mo.", "Plan costs $129/mo."))
    check("different percent incompatible", not claims_compatible("Margin is 67%.", "Margin is 61%."))
    check("temporal marker incompatible", not claims_compatible("Plan costs $99/mo.", "Plan used to cost $99/mo."))
    check("negation incompatible", not claims_compatible("The site is live.", "The site is not live."))
    check("bare numbers ignored", claims_compatible("Port 8000 is the API.", "Port 8000 API is healthy."))
    check("no values either side compatible", claims_compatible("The office is open.", "Office hours are open to all."))

    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "t.db")
        os.environ["ATLAS_DB_PATH"] = db
        s = AtlasStore(db_path=db).open()

        print("\n2. put() refuses to merge non-equivalent near-duplicates")
        a = s.put("The support plan costs $99 per month.", kind="fact", veracity="stated",
                  source_ref="t:1", importance=0.8)
        c = s.put("The support plan costs $99 per month.", kind="fact", veracity="stated", source_ref="t:2")
        check("same claim still dedups", c["id"] == a["id"] and c.get("deduped"), str(c)[:80])

        b = s.put("The support plan costs $129 per month.", kind="fact", veracity="stated",
                  source_ref="t:3", importance=0.8)
        check("changed value is a new atom (not merged)", b["id"] != a["id"], str(b)[:80])
        check("old atom text untouched", s.get_by_id(a["id"])["text"].endswith("$99 per month."))

        d = s.put("The support plan used to cost $99 per month.", kind="fact", veracity="stated",
                  source_ref="t:4", importance=0.7)
        check("historical variant is a new atom (not merged)", d["id"] != a["id"], str(d)[:80])

        e = s.put("The support plan is not $129 per month.", kind="fact", veracity="stated",
                  source_ref="t:5", importance=0.7)
        check("negation is a new atom (not merged)", e["id"] not in (a["id"], b["id"]), str(e)[:80])

        print("\n3. a dedup merge keeps incoming evidence")
        p1 = s.put("The onboarding call lasts 45 minutes.", kind="fact", veracity="inferred",
                   confidence=0.5, source_ref="call:1", tags=["onboarding"], importance=0.5)
        p2 = s.put("The onboarding call lasts 45 minutes.", kind="fact", veracity="stated",
                   confidence=0.95, source_ref="doc:2", tags=["training"], importance=0.6)
        check("compatible duplicate merges", p2["id"] == p1["id"] and p2.get("deduped"), str(p2)[:80])
        merged = s.get_by_id(p1["id"])
        check("tags unioned", '"onboarding"' in merged["tags"] and '"training"' in merged["tags"], merged["tags"])
        check("veracity upgraded to the stronger tag", merged["veracity"] == "stated", merged["veracity"])
        check("confidence raised to max", float(merged["confidence"]) == 0.95, str(merged["confidence"]))
        srcs = [x["source_ref"] for x in s.get_sources(p1["id"])]
        check("both independent sources recorded", srcs == ["call:1", "doc:2"], str(srcs))
        s.close()

    print("=" * 60)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
