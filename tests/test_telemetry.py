"""ATLAS telemetry + merged-duplicate verification (Phase 11).

Run:  ~/.hermes/scripts/atlas-py tests/test_telemetry.py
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
    print("ATLAS telemetry verification")
    print("=" * 60)
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "atlas-test.db")
        os.environ["ATLAS_DB_PATH"] = db
        s = AtlasStore(db_path=db).open()

        a = s.put("The support plan is priced at $99/mo.",
                  kind="fact", veracity="stated", source_ref="test:1", importance=0.8)
        s.put("The ATLAS store runs in SQLite with WAL mode.",
              kind="fact", veracity="tool", source_ref="test:2", importance=0.6)

        print("\n1. recall logging")
        before = s.conn.execute("SELECT COUNT(*) c FROM recall_log").fetchone()["c"]
        hits = s.search("support plan price", limit=5, source="test")
        after = s.conn.execute("SELECT COUNT(*) c FROM recall_log").fetchone()["c"]
        check("search writes one recall_log row", after == before + 1, f"{before}->{after}")
        row = s.conn.execute("SELECT * FROM recall_log ORDER BY id DESC LIMIT 1").fetchone()
        check("query stored", row["query"] == "support plan price")
        check("source tag stored", row["source"] == "test")
        check("result ids stored", a["id"] in row["result_ids"])
        check("latency recorded", row["latency_ms"] is not None and row["latency_ms"] >= 0)
        check("verdict starts empty", row["verdict"] is None)

        print("\n2. verdict loop")
        v = s.verdict("used", atom_id=a["id"])
        check("verdict ok", v.get("ok") is True, str(v))
        check("verdict attached to latest recall", v.get("recall_id") == row["id"], str(v))
        fb = s.conn.execute("SELECT * FROM atom_feedback WHERE atom_id=?", (a["id"],)).fetchone()
        check("atom_feedback used=1", fb is not None and fb["used"] == 1, str(dict(fb) if fb else None))
        bad = s.verdict("nonsense", atom_id=a["id"])
        check("invalid verdict rejected", bad.get("ok") is False)
        s.search("support plan price again", limit=5, source="test")
        s.verdict("outdated", atom_id=a["id"])
        fb = s.conn.execute("SELECT * FROM atom_feedback WHERE atom_id=?", (a["id"],)).fetchone()
        check("outdated counted separately", fb["outdated"] == 1 and fb["used"] == 1)

        print("\n3. report")
        rep = s.recall_report(days=7)
        check("report shape", {"recalls", "latency_ms", "verdicts", "top_atoms"} <= set(rep), str(rep))
        check("report counts recalls", rep["recalls"] >= 2, str(rep))
        check("report has verdict mix", rep["verdicts"].get("used", 0) >= 1, str(rep["verdicts"]))

        print("\n3b. verdict cannot attach to a recall that never returned the atom")
        other = s.put("Unrelated fact with no recall yet.", kind="fact", veracity="stated",
                      source_ref="test:9", dedup=False)
        before_row = s.conn.execute(
            "SELECT id, verdict FROM recall_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        res = s.verdict("used", atom_id=other["id"])
        check("verdict rejected when atom was never recalled", res.get("ok") is False, str(res))
        after_row = s.conn.execute(
            "SELECT id, verdict FROM recall_log ORDER BY id DESC LIMIT 1"
        ).fetchone()
        check("latest recall's verdict unchanged", before_row["id"] == after_row["id"]
              and before_row["verdict"] == after_row["verdict"], str(dict(after_row)))

        print("\n4. merged duplicates are hidden from recall")
        m = s.put("ATLAS keeps its store in SQLite using WAL mode.",
                  kind="fact", veracity="tool", source_ref="test:3", dedup=False)
        s.conn.execute("UPDATE atoms SET merged_into=? WHERE id=?",
                       (s.conn.execute("SELECT id FROM atoms WHERE source_ref='test:2'").fetchone()["id"], m["id"]))
        s.conn.commit()
        hits = s.search("SQLite WAL", limit=10)
        ids = [h["id"] for h in hits]
        check("merged atom hidden by default", ids.count(m["id"]) == 0, str(ids))
        hits2 = s.search("SQLite WAL", limit=10, include_superseded=True)
        check("merged atom visible with include_superseded", m["id"] in [h["id"] for h in hits2])

        print("\n5. dedup skips superseded and merged atoms")
        old = s.put("Docker runs as a system daemon only.", kind="fact", veracity="tool",
                    source_ref="test:4", dedup=False)
        new = s.put("Docker runs as a system daemon only.", kind="fact", veracity="stated",
                    source_ref="test:5", supersedes=old["id"], dedup=False)
        again = s.put("Docker runs as a system daemon only.", kind="fact", veracity="tool",
                      source_ref="test:6")
        check("new copy does not merge into the superseded old version",
              again["id"] != old["id"], str(again.get("id")))
        s.close()

    print("=" * 60)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
