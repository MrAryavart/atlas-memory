"""ATLAS Thoughts verification (Phase 13).

Run:  ~/.hermes/scripts/atlas-py tests/test_thoughts.py
Uses a fresh throwaway DB — never the live system.
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from atlas_memory import thoughts as T  # noqa: E402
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
    print("ATLAS thoughts verification")
    print("=" * 60)
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "atlas-test.db")
        os.environ["ATLAS_DB_PATH"] = db
        s = AtlasStore(db_path=db).open()

        a = s.put(
            "The support plan is priced at $99/mo and includes call screening.",
            kind="fact", veracity="stated", source_ref="session:2026-11-02:14", importance=0.8,
        )
        s.put("The user's gym membership runs Monday to Wednesday at 19:00.",
              kind="fact", veracity="stated", source_ref="session:2026-11-05:3", importance=0.5)

        print("\n1. relevant context → one thought")
        t = T.consider(s, "how much should we quote for the support plan?")
        check("thought delivered", t is not None and t.get("speak") is True, str(t))
        check("returns the right atom", t and t["atom_id"] == a["id"], str(t and t["atom_id"]))
        check("note carries atom id", t and f"[{a['id']}]" in t["note"], t and t["note"])
        check("note carries source_ref", t and "session:2026-11-02:14" in t["note"], t and t["note"])
        check("sim recorded", t and 0.0 < t["sim"] <= 1.0, str(t and t.get("sim")))

        print("\n2. cooldown suppresses a repeat")
        t2 = T.consider(s, "how much should we quote for the support plan?")
        check("second immediate check is silent", t2 is None, str(t2))

        print("\n3. irrelevant context → silence")
        t3 = T.consider(s, "quantum chromodynamics lattice renormalization group flow", sim_floor=0.8)
        check("unrelated context silent", t3 is None, str(t3))

        print("\n4. reader verdict teaches the gate")
        s.verdict("already_knew", atom_id=a["id"])
        s.verdict("already_knew", atom_id=a["id"])
        s.conn.execute("DELETE FROM thought_log WHERE atom_id=?", (a["id"],))  # simulate cooldown passing
        s.conn.commit()
        t4 = T.consider(s, "how much should we quote for the support plan?")
        check("atom suppressed after 2× already_knew and 0 uses", t4 is None, str(t4))
        fb = s.conn.execute("SELECT * FROM atom_feedback WHERE atom_id=?", (a["id"],)).fetchone()
        check("feedback counted", fb is not None and fb["already_knew"] >= 2, str(dict(fb) if fb else None))

        print("\n5. a 'used' verdict keeps an atom alive")
        b = s.put("Acme invoices are sent on the 1st of each month.",
                  kind="fact", veracity="stated", source_ref="session:2026-12-01:2", importance=0.7)
        tb = T.consider(s, "when do we send the Acme invoices?")
        check("invoice atom delivered", tb is not None and tb["atom_id"] == b["id"], str(tb))
        s.verdict("used", atom_id=b["id"])
        s.conn.execute("DELETE FROM thought_log WHERE atom_id=?", (b["id"],))
        s.conn.commit()
        tb2 = T.consider(s, "when do we send the Acme invoices?")
        check("used atom still eligible after cooldown", tb2 is not None, str(tb2))

        print("\n6. funnel")
        f = T.funnel(s, days=7)
        check("funnel shape", {"checks", "delivered", "verdicts", "precision_used_per_judged"} <= set(f), str(f))
        check("funnel counts checks", f["checks"] >= 4, str(f))
        check("funnel counts deliveries", f["delivered"] >= 1, str(f))
        check("funnel has verdicts", f["verdicts"].get("used", 0) >= 1, str(f["verdicts"]))
        s.close()

    print("=" * 60)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
