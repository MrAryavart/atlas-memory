"""ATLAS versioning verification — automatic value supersede, history, as-of recall.

Covers the "bread was 2.99, now 3.15" requirement:
  * a restated claim with a changed value chains automatically (no id needed)
  * recall returns only the current value; history holds both
  * search(as_of=...) answers "what did the store say on that date"
  * guards: different subject, negations, history markers ("used to"),
    non-versioned kinds (event/task) and auto_version=False do not chain

Run:  python tests/test_versions.py   (throwaway DB — never the live system)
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


def ids(rows):
    return [r["id"] for r in rows]


def main():
    print("ATLAS versioning verification")
    print("=" * 60)
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "v.db")
        os.environ["ATLAS_DB_PATH"] = db
        s = AtlasStore(db_path=db).open()

        # --- the bread case ------------------------------------------------
        v1 = s.put("Bread price is $2.99 per loaf", kind="fact", veracity="stated",
                   source_ref="t:1", importance=0.6)
        v2 = s.put("Bread price is $3.15 per loaf", kind="fact", veracity="stated",
                   source_ref="t:2", importance=0.6)
        check("value change creates a new atom", v2["id"] != v1["id"])
        check("new atom supersedes the old one automatically",
              v2.get("supersedes") == v1["id"], f"supersedes={v2.get('supersedes')}")
        check("return carries auto_superseded", v2.get("auto_superseded") == v1["id"])

        cur = s.search("bread price per loaf", limit=5, log=False)
        check("recall returns the current price only", [r["id"] for r in cur] == [v2["id"]],
              str([(r["text"], r["id"]) for r in cur]))
        check("current price text is the new one", "3.15" in cur[0]["text"])

        with_old = s.search("bread price per loaf", limit=5, log=False, include_superseded=True)
        check("include_superseded shows both versions",
              {v1["id"], v2["id"]} <= set(ids(with_old)))

        # --- history -------------------------------------------------------
        h = s.history(v2["id"])
        check("history from the newest id lists newest first",
              [x["id"] for x in h] == [v2["id"], v1["id"]], str(ids(h)))
        check("history from the oldest id lists the same chain",
              [x["id"] for x in s.history(v1["id"])] == [v2["id"], v1["id"]])
        check("history keeps each version's own value",
              {x["text"] for x in h} == {"Bread price is $2.99 per loaf", "Bread price is $3.15 per loaf"})
        check("history of an unknown id is empty", s.history("at_nope") == [])

        # --- as-of ---------------------------------------------------------
        before = s.search("bread price per loaf", limit=5, log=False, as_of=v1["created_at"])
        check("as_of the first version's time returns the old price",
              [r["id"] for r in before] == [v1["id"]], str([(r["text"], r["id"]) for r in before]))
        after = s.search("bread price per loaf", limit=5, log=False, as_of=v2["created_at"])
        check("as_of the new version's time returns the new price",
              [r["id"] for r in after] == [v2["id"]])
        check("as_of a date-only value works",
              len(s.search("bread price per loaf", limit=5, log=False, as_of="2999-01-01")) == 1)
        check("as_of before anything existed returns nothing",
              s.search("bread price per loaf", limit=5, log=False, as_of="1999-01-01") == [])

        # --- a third change keeps the full chain ---------------------------
        v3 = s.put("Bread price is $3.49 per loaf", kind="fact", source_ref="t:3")
        check("third change chains onto the second", v3.get("supersedes") == v2["id"])
        check("history is three deep", [x["id"] for x in s.history(v1["id"])] == [v3["id"], v2["id"], v1["id"]])
        mid = s.search("bread price per loaf", limit=5, log=False, as_of=v2["created_at"])
        check("as_of the middle version returns the middle price",
              [r["id"] for r in mid] == [v2["id"]], str([(r["text"], r["id"]) for r in mid]))
        cur = s.search("bread price per loaf", limit=5, log=False)
        check("recall returns only the newest of three", [r["id"] for r in cur] == [v3["id"]])

        # --- guards: things that must NOT chain ---------------------------
        r1 = s.put("Rent is $1,200 per month", kind="fact", source_ref="t:4")
        r2 = s.put("Rent is $1,500 per month", kind="fact", source_ref="t:5")
        check("same claim, new value on another unit chains", r2.get("supersedes") == r1["id"])

        p1 = s.put("Phone plan is $45 per month", kind="fact", source_ref="t:6")
        p2 = s.put("Internet plan is $60 per month", kind="fact", source_ref="t:7")
        check("different subject with a different value does not chain",
              p2.get("supersedes") is None and p1["id"] != p2["id"])

        n1 = s.put("I do not own a car", kind="fact", source_ref="t:8")
        n2 = s.put("I own a car", kind="fact", source_ref="t:9")
        check("a negation does not chain", n2.get("supersedes") is None)
        check("both negation states stay in the store", len([r for r in s.search("own a car", limit=5, log=False, include_superseded=True)]) >= 2)

        f1 = s.put("The permit fee is $50", kind="fact", source_ref="t:10")
        f2 = s.put("The permit fee used to be $25", kind="fact", source_ref="t:11")
        check("an explicit history marker blocks auto-chaining", f2.get("supersedes") is None)
        check("old fee still retrievable", f1["id"] in ids(s.search("permit fee", limit=5, log=False)))

        e1 = s.put("Lunch cost $12", kind="event", source_ref="t:12")
        e2 = s.put("Lunch cost $15", kind="event", source_ref="t:13")
        check("event kind never auto-chains", e2.get("supersedes") is None and e1["id"] != e2["id"])

        a1 = s.put("Tea price is $3", kind="fact", source_ref="t:14")
        a2 = s.put("Tea price is $4", kind="fact", source_ref="t:15", auto_version=False)
        check("auto_version=False disables chaining", a2.get("supersedes") is None)

        # --- explicit supersedes still works and links history -------------
        x1 = s.put("Wifi password is alpha1", kind="fact", source_ref="t:16")
        x2 = s.put("Wifi password is beta2", kind="fact", source_ref="t:17", supersedes=x1["id"])
        check("explicit supersedes still chains", x2.get("supersedes") == x1["id"])
        check("explicit chain is in history", [x["id"] for x in s.history(x1["id"])] == [x2["id"], x1["id"]])

        # --- prefetch-style search (limit from config) still sees only the current
        top = ids(s.search("bread price", limit=3, log=False))
        check("default search excludes every superseded bread version",
              v3["id"] in top and v1["id"] not in top and v2["id"] not in top)

        s.close()

    print("=" * 60)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
