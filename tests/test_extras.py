"""ATLAS explain / graph / portability / feedback verification.

Run:  ~/.hermes/scripts/atlas-py tests/test_extras.py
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
    print("ATLAS extras verification")
    print("=" * 60)
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "t.db")
        os.environ["ATLAS_DB_PATH"] = db
        s = AtlasStore(db_path=db).open()

        a = s.put("The billing run happens on the 15th.", kind="fact", veracity="stated",
                  source_ref="t:1", importance=0.6, tags=["billing"])
        b = s.put("Invoices are emailed to the finance team.", kind="fact", veracity="stated",
                  source_ref="t:2", importance=0.6)
        c = s.put("The finance team uses the ledger spreadsheet.", kind="fact", veracity="tool",
                  source_ref="t:3", importance=0.5)

        print("\n1. explain mode")
        hits = s.search("billing run", limit=3, explain=True, log=False)
        ex = hits[0].get("explain", {})
        check("explain block present", {"fts_rank", "vec_rank", "vec_sim", "rrf", "importance",
                                        "confidence", "veracity", "score"} <= set(ex), str(ex))
        check("explain explains the top hit", hits[0]["id"] == a["id"], str([h["id"] for h in hits]))

        print("\n2. graph traversal (recursive CTE over edges)")
        s.conn.execute("INSERT INTO edges(from_id,to_id,relation,weight,created_at) VALUES (?,?,?,?,?)",
                       (a["id"], b["id"], "related_to", 0.9, "2026-01-01T00:00:00+00:00"))
        s.conn.execute("INSERT INTO edges(from_id,to_id,relation,weight,created_at) VALUES (?,?,?,?,?)",
                       (b["id"], c["id"], "related_to", 0.8, "2026-01-01T00:00:00+00:00"))
        s.conn.commit()
        one = {r["id"]: r["depth"] for r in s.related(a["id"], hops=1)}
        check("1 hop finds the direct neighbour", one.get(b["id"]) == 1 and c["id"] not in one, str(one))
        two = {r["id"]: r["depth"] for r in s.related(a["id"], hops=2)}
        check("2 hops reaches the second neighbour", two.get(c["id"]) == 2, str(two))

        print("\n3. export / import JSONL")
        path = os.path.join(tmp, "export.jsonl")
        n = s.export_jsonl(path)
        check("export wrote all atoms", n == 3, str(n))
        db2 = os.path.join(tmp, "t2.db")
        s2 = AtlasStore(db_path=db2).open()
        res = s2.import_jsonl(path)
        check("import inserted all atoms", res["inserted"] == 3 and res["skipped"] == 0, str(res))
        got = s2.get_by_id(a["id"])
        check("import preserves id/text/veracity", got.get("text") == a["text"] and got.get("veracity") == "stated")
        check("imported atom is searchable", any(h["id"] == a["id"] for h in s2.search("billing run", limit=3, log=False)))
        res2 = s2.import_jsonl(path)
        check("re-import is idempotent", res2["inserted"] == 0 and res2["skipped"] == 3, str(res2))
        s2.close()

        print("\n4. feedback nudges importance")
        imp0 = float(s.get_by_id(a["id"])["importance"])
        s.search("billing run", limit=3)  # logged so the verdict can attach
        s.verdict("used", atom_id=a["id"])
        imp1 = float(s.get_by_id(a["id"])["importance"])
        check("'used' raises importance", abs(imp1 - min(1.0, imp0 + 0.05)) < 1e-6, f"{imp0}->{imp1}")
        s.search("billing run", limit=3)
        s.verdict("outdated", atom_id=a["id"])
        imp2 = float(s.get_by_id(a["id"])["importance"])
        check("'outdated' lowers importance", abs(imp2 - imp1 * 0.85) < 1e-6, f"{imp1}->{imp2}")
        s.close()

    print("=" * 60)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
