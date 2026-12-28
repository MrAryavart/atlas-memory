"""ATLAS conflict surfacing — recalled atoms that disagree with a newer atom.

Curation flags `may_conflict` pairs and queues them for review (never auto-resolved).
prefetch() must make that visible: when a recalled atom has a newer conflicting atom,
the line carries a NOTE naming the newer value and its id, so the answer can prefer it.

Run:  python tests/test_conflicts.py   (throwaway DB — never the live system)
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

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
    print("ATLAS conflict surfacing verification")
    print("=" * 60)
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "c.db")
        os.environ["ATLAS_DB_PATH"] = db
        os.environ["ATLAS_MEMORY_DIR"] = os.path.join(tmp, "memory")
        from atlas_memory.curation import relink
        from atlas_memory.store import AtlasStore

        s = AtlasStore(db_path=db).open()
        old = s.put("The permit fee is $50", kind="fact", source_ref="t:1")
        # "used to" blocks auto-versioning (a historical statement), so both stay live
        new = s.put("The permit fee used to be $25", kind="fact", source_ref="t:2")
        check("historical phrasing did not auto-chain", new.get("supersedes") is None)
        check("newer atom created after the older", new["created_at"] >= old["created_at"])

        rep = relink(s, days=30, k=10, related_min=0.55, dup_min=0.999, write=True)
        check("curation flagged a conflict pair", rep.get("conflict_pairs", 0) >= 1, str(rep.get("conflict_pairs")))

        cf = s.conflicts_for([old["id"], new["id"]])
        check("conflicts_for reports the older atom's newer counterpart",
              any(c["id"] == new["id"] for c in cf.get(old["id"], [])), str(cf))
        check("no conflict recorded for unrelated ids", s.conflicts_for(["at_none"]) == {})

        # prefetch (provider path) must annotate the older atom with the newer value
        from atlas_memory import AtlasMemoryProvider
        p = AtlasMemoryProvider()
        p.initialize(session_id="sess-conflict")
        block = p.prefetch("what is the permit fee")
        check("prefetch mentions the recalled atom", old["id"] in block, block[:300])
        check("prefetch notes the newer conflicting value",
              "newer atom with a different value" in block and new["id"] in block, block[:600])
        check("the newer atom is not itself flagged as outdated",
              block.count("newer atom with a different value") == 1, str(block.count("newer atom with a different value")))
        p.shutdown()
        s.close()

    print("=" * 60)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
