"""ATLAS Wiki verification (Phase 12).

Run:  ~/.hermes/scripts/atlas-py tests/test_wiki.py
Uses a fresh throwaway DB — never the live system.
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from atlas_memory import wiki as W  # noqa: E402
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
    print("ATLAS wiki verification")
    print("=" * 60)
    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "atlas-test.db")
        os.environ["ATLAS_DB_PATH"] = db
        os.environ["ATLAS_MEMORY_DIR"] = tmp
        s = AtlasStore(db_path=db).open()

        a1 = s.put("The support plan targets $99/mo.",
                   kind="fact", veracity="stated", source_ref="session:test:1", importance=0.8)
        a2 = s.put("Acme Tools is paused while the support plan is built.",
                   kind="fact", veracity="stated", source_ref="session:test:2", importance=0.7)

        print("\n1. create + tag facts")
        res = W.upsert_page(s, "Acme Tools", title="Acme Tools",
                            summary="Acme's marketing arm.", body="Currently paused.",
                            owners=["ops"], atom_ids=[a1["id"], a2["id"]])
        check("page created with slugified key", res["ok"] and res["slug"] == "acme-tools", str(res)[:120])
        page = W.get_page(s, "acme-tools")
        check("facts tagged to page", len(page["facts"]) == 2, str(len(page["facts"])))
        check("owners stored as list", page["owners"] == ["ops"])
        check("tier defaults public", page["tier"] == "public")

        print("\n2. render")
        md = W.render_markdown(s, "acme-tools")
        check("frontmatter present", md.startswith("---\npage: acme-tools"))
        check("fact carries atom id", f"[{a1['id']}]" in md)
        check("body rendered", "Currently paused." in md)
        check("sources section cites source_ref", "session:test:1" in md)
        p = W.render_page(s, "acme-tools")
        check("file written", p.exists() and p.read_text() == md, str(p))

        print("\n3. revisions")
        revs = W.revisions(s, "acme-tools")
        check("revision recorded", len(revs) >= 1, str(len(revs)))
        W.upsert_page(s, "acme-tools", body="Paused until 2027.", note="edit body")
        revs = W.revisions(s, "acme-tools")
        check("edit creates a new revision", len(revs) == 2, str(len(revs)))
        check("newest revision first", revs[0]["body"] == "Paused until 2027.")

        print("\n4. agent proposals go through review, not direct write")
        n = W.upsert_page(s, "acme-tools", body="AGENT GUESS", propose=True,
                          source_ref="agent:test")
        check("proposed edit returns review id", n.get("proposed") is True and n.get("review_id"), str(n))
        page = W.get_page(s, "acme-tools")
        check("page unchanged by proposal", "AGENT GUESS" not in page["body"], page["body"])

        print("\n5. live view: superseded facts drop off the page")
        a3 = s.put("The support plan targets $129/mo.",
                   kind="fact", veracity="stated", source_ref="session:test:3",
                   supersedes=a1["id"], importance=0.8, dedup=False)
        W.add_facts(s, "acme-tools", [a3["id"]])
        page = W.get_page(s, "acme-tools")
        texts = " ".join(f["text"] for f in page["facts"])
        check("superseded fact hidden", "249/mo" not in texts, texts)
        check("new version shown", "129/mo" in texts, texts)

        print("\n6. list")
        pages = W.list_pages(s)
        check("list shows page with fact count", len(pages) == 1 and pages[0]["facts"] == 2, str(pages))
        s.close()

    print("=" * 60)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    return 0 if FAIL == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
