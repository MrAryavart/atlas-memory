"""ATLAS Phase 2 verification — put/get round-trip + FTS + vector + curation.

Run:  ~/.hermes/hermes-agent/venv/bin/python tests/test_store.py
Uses a fresh throwaway DB (ATLAS_DB_PATH) — never the live system.
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from atlas_memory.store import AtlasStore  # noqa: E402
from atlas_memory import config  # noqa: E402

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
    print("ATLAS Phase 2 verification")
    print("=" * 60)

    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "atlas-test.db")
        os.environ["ATLAS_DB_PATH"] = db
        store = AtlasStore(db_path=db).open()

        # --- 1. put/get round-trip ---------------------------------------
        print("\n1. put/get round-trip")
        a = store.put(
            "The release plan targets a partner in Eastern Canada (NB/NS/PE/NL).",
            kind="fact", veracity="stated", source_ref="session:test:1", importance=0.9,
            tags=["release", "strategy"],
        )
        check("put returns atom with id", "id" in a and a["id"].startswith("at_"), str(a))
        check("veracity stored", a["veracity"] == "stated")
        check("source_ref stored", a["source_ref"] == "session:test:1")
        check("tags stored", a["tags"] == '["release", "strategy"]')

        got = store.get_by_id(a["id"])
        check("get_by_id round-trip", got["text"] == a["text"])

        # --- 2. kind/veracity validation ----------------------------------
        print("\n2. validation")
        try:
            store.put("bad kind", kind="nope")
            check("rejects invalid kind", False)
        except ValueError:
            check("rejects invalid kind", True)
        try:
            store.put("bad veracity", veracity="nope")
            check("rejects invalid veracity", False)
        except ValueError:
            check("rejects invalid veracity", True)

        # --- 3. hybrid search (FTS + vector) ------------------------------
        print("\n3. hybrid search")
        store.put("Widget Works is a demo project used to prove skills in interviews.",
                  kind="fact", veracity="tool", source_ref="session:test:2", importance=0.8)
        store.put("Ollama Cloud is the primary LLM provider for all Hermes profiles.",
                  kind="fact", veracity="stated", source_ref="session:test:3", importance=0.6)
        store.put("The user invests in index ETFs plus a few blue-chip stocks.",
                  kind="fact", veracity="stated", source_ref="session:test:4", importance=0.7)
        store.put("The dograh voice platform runs on port 3010 with API on 8000.",
                  kind="fact", veracity="tool", source_ref="session:test:5", importance=0.4)
        store.put("The user prefers lean viable models over over-engineered frameworks.",
                  kind="preference", veracity="stated", source_ref="session:test:6", importance=0.9)

        r = store.search("partner Eastern Canada", limit=3)
        check("semantic search finds release plan", len(r) > 0 and "partner" in r[0]["text"],
              f"got {len(r)} results, top: {r[0]['text'][:60] if r else None}")
        check("top result has score", "score" in r[0])

        r = store.search("Widget Works", limit=3)
        check("keyword (FTS) search finds Widget Works", len(r) > 0 and "Widget" in r[0]["text"],
              f"got {len(r)} results, top: {r[0]['text'][:60] if r else None}")

        r = store.search("voice platform", limit=3)
        check("vector search finds dograh", any("dograh" in x["text"] for x in r),
              f"top: {[x['text'][:40] for x in r]}")

        # --- 4. dedup ------------------------------------------------------
        print("\n4. dedup")
        b = store.put("The release plan targets a partner in Eastern Canada (NB/NS/PE/NL).",
                      kind="fact", veracity="stated", source_ref="session:test:1b", importance=0.95)
        check("near-duplicate merged (same id)", b["id"] == a["id"], f"{b['id']} vs {a['id']}")
        check("importance bumped", float(b["importance"]) >= 0.9, str(b.get("importance")))

        # --- 5. expiry -----------------------------------------------------
        print("\n5. expiry")
        store.put("2026 utility rate is 15.84 cents per kWh.", kind="fact", veracity="tool",
                  source_ref="session:test:7", importance=0.5,
                  valid_until="2026-01-01T00:00:00+00:00")  # already expired
        r = store.search("utility rate", limit=5)
        check("expired atom excluded from recall", not any("15.84" in x["text"] for x in r),
              f"results: {[x['text'][:30] for x in r]}")
        r = store.search("utility rate", limit=5, include_expired=True)
        check("expired atom visible with include_expired", any("15.84" in x["text"] for x in r))

        # --- 6. importance decay ------------------------------------------
        print("\n6. importance decay")
        old = store.put("This atom is old and should decay.", kind="fact", veracity="tool",
                        source_ref="session:test:8", importance=0.8)
        store.conn.execute("UPDATE atoms SET updated_at='2000-01-01T00:00:00+00:00' WHERE id=?",
                           (old["id"],))
        store.conn.commit()
        n = store.decay_importance(days=config.IMPORTANCE_DECAY_HALFLIFE_DAYS)
        check("old atom decayed", n >= 1, f"decayed {n}")
        check("importance halved", float(store.get_by_id(old["id"])["importance"]) <= 0.41,
              str(store.get_by_id(old["id"])["importance"]))

        # --- 7. stats ------------------------------------------------------
        print("\n7. stats")
        s = store.stats()
        check("atoms counted", s["atoms"] >= 7, str(s["atoms"]))
        check("fts rows match", s["fts_rows"] == s["atoms"], f"fts={s['fts_rows']} atoms={s['atoms']}")
        check("vec rows match", s["vec_rows"] == s["atoms"], f"vec={s['vec_rows']} atoms={s['atoms']}")
        check("veracity breakdown", "stated" in s["veracity"] and "tool" in s["veracity"], str(s["veracity"]))

        # --- 8. version chaining (supersedes) -----------------------------
        print("\n8. version chaining (supersedes)")
        v1 = store.put("I have 100 dollars in savings.", kind="fact", veracity="stated",
                       source_ref="session:test:9", importance=0.8)
        v2 = store.put("I have 150 dollars in savings.", kind="fact", veracity="stated",
                       source_ref="session:test:10", importance=0.8, supersedes=v1["id"])
        check("new version is a new atom", v2["id"] != v1["id"])
        check("new version stores supersedes", v2["supersedes"] == v1["id"])
        r = store.search("how much savings do I have", limit=5)
        check("old version hidden from recall", not any("100 dollars" in x["text"] for x in r),
              f"results: {[x['text'][:40] for x in r]}")
        r = store.search("how much savings do I have", limit=5, include_superseded=True)
        check("old version visible with include_superseded", any("100 dollars" in x["text"] for x in r))
        check("old version still retrievable by id", store.get_by_id(v1["id"])["text"] == "I have 100 dollars in savings.")

        # --- 8b. supersede must NOT dedup into the old atom ----------------
        print("\n8b. supersede skips dedup (task completion case)")
        task1 = store.put("Task: call the bank by Friday.", kind="task", veracity="stated",
                          source_ref="session:test:13", importance=0.8, pinned=True)
        task2 = store.put("Task: call the bank by Friday.", kind="task", veracity="tool",
                          source_ref="session:test:14", importance=0.8, pinned=True,
                          supersedes=task1["id"])  # identical text, but a NEW version
        check("supersede creates new atom even with identical text", task2["id"] != task1["id"])
        check("new task stores supersedes", task2["supersedes"] == task1["id"])
        r = store.search("call the bank", limit=5)
        check("old task hidden (only one task atom in recall)", sum("call the bank" in x["text"] for x in r) == 1,
              f"results: {[x['text'][:40] for x in r]}")

        # --- 9. pinning (permanent facts never decay) --------------------
        print("\n9. pinning")
        pin = store.put("The sun is part of the solar system.", kind="fact", veracity="stated",
                        source_ref="session:test:11", importance=0.9, pinned=True)
        store.conn.execute("UPDATE atoms SET updated_at='2000-01-01T00:00:00+00:00' WHERE id=?",
                           (pin["id"],))
        store.conn.commit()
        n = store.decay_importance(days=config.IMPORTANCE_DECAY_HALFLIFE_DAYS)
        check("pinned atom skipped by decay", float(store.get_by_id(pin["id"])["importance"]) == 0.9,
              str(store.get_by_id(pin["id"])["importance"]))
        r = store.search("sun solar system", limit=5)
        check("pinned atom recallable", any("solar system" in x["text"] for x in r))

        # --- 10. auto-decay wiring (_maybe_decay) -------------------------
        print("\n10. auto-decay wiring")
        store.conn.execute("DELETE FROM meta WHERE key='decay_last_run'")
        store.conn.commit()
        old2 = store.put("This stale atom should be auto-decayed.", kind="fact", veracity="tool",
                         source_ref="session:test:12", importance=0.8)
        store.conn.execute("UPDATE atoms SET updated_at='2000-01-01T00:00:00+00:00' WHERE id=?",
                           (old2["id"],))
        store.conn.commit()
        store.search("stale atom auto decay", limit=3)  # triggers _maybe_decay
        check("auto-decay ran (old atom halved)", float(store.get_by_id(old2["id"])["importance"]) <= 0.41,
              str(store.get_by_id(old2["id"])["importance"]))
        before = float(store.get_by_id(old2["id"])["importance"])
        store.search("stale atom auto decay again", limit=3)  # second call same interval
        check("auto-decay throttled (no double-run)", float(store.get_by_id(old2["id"])["importance"]) == before,
              f"before={before} after={store.get_by_id(old2['id'])['importance']}")

        store.close()

    print("=" * 60)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
