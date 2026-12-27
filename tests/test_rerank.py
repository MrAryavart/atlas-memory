"""ATLAS reranker verification — the optional cross-encoder path in store.search().

A stub reranker is injected (no model download, no network): it scores by reversed source
order, so the test can see the re-ordering, the score field, the explain entry, and the
fallbacks (config off by default, missing model → plain RRF order).

Run:  python tests/test_rerank.py
Uses a fresh throwaway DB (ATLAS_DB_PATH) — never the live system.
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from atlas_memory import config  # noqa: E402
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


class ReverseReranker:
    """Scores lower for atoms that RRF ranked higher, so reranking must reorder them."""

    def rerank(self, query: str, docs):
        return [float(i) for i in range(len(docs))]


def main():
    print("ATLAS reranker verification")
    print("=" * 60)
    old_model, old_top = config.RERANK_MODEL, config.RERANK_TOP_N
    try:
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "t.db")
            os.environ["ATLAS_DB_PATH"] = db
            s = AtlasStore(db_path=db).open()

            first = s.put("The support team answers tickets within four business hours.",
                          kind="fact", veracity="stated", source_ref="t:1", importance=0.6)
            s.put("The warehouse tracks sorted batches for the east depot and keeps them for 60 days.",
                  kind="fact", veracity="tool", source_ref="t:2", importance=0.5)
            s.put("Office parking permits cost $30 per quarter for staff.",
                  kind="fact", veracity="stated", source_ref="t:3", importance=0.6)

            # 1) default: rerank off when the env var is unset
            config.RERANK_MODEL = ""
            plain = s.search("support plan cost", limit=3, log=False)
            check("default search returns no rerank_score", all("rerank_score" not in r for r in plain))
            check("default search returns 3 atoms", len(plain) == 3)

            # 2) rerank=True with no model configured → unchanged, no crash
            no_model = s.search("support plan cost", limit=3, log=False, rerank=True)
            check("rerank=True without a model falls back quietly",
                  [r["id"] for r in no_model] == [r["id"] for r in plain])

            # 3) a stub cross-encoder reverses the fused order
            s._reranker = ReverseReranker()
            config.RERANK_MODEL = "stub/reranker"
            rr = s.search("support plan cost", limit=3, log=False, rerank=True, explain=True)
            check("reranked search returns 3 atoms", len(rr) == 3)
            check("every reranked atom carries rerank_score", all("rerank_score" in r for r in rr))
            check("explain block carries the rerank score",
                  all("rerank" in (r.get("explain") or {}) for r in rr))
            check("order changed from the RRF order",
                  [r["id"] for r in rr] != [r["id"] for r in plain])
            check("first reranked atom is the last RRF atom",
                  rr[0]["id"] == plain[-1]["id"], f"{rr[0]['id']} vs {plain[-1]['id']}")
            check("rerank scores are sorted high→low",
                  all(rr[i]["rerank_score"] >= rr[i + 1]["rerank_score"] for i in range(len(rr) - 1)))

            # 4) rerank=False disables it even with a model configured
            off = s.search("support plan cost", limit=3, log=False, rerank=False)
            check("rerank=False skips the model", all("rerank_score" not in r for r in off))

            # 5) config default (model set, rerank=None) turns it on
            auto = s.search("support plan cost", limit=3, log=False)
            check("ATLAS_RERANK_MODEL set → rerank on by default", auto[0]["id"] == plain[-1]["id"])

            # 6) RERANK_TOP_N limits how many candidates are re-scored; the tail stays in place
            config.RERANK_TOP_N = 1
            top1 = s.search("support plan cost", limit=3, log=False, rerank=True)
            check("RERANK_TOP_N=1 leaves the fused order intact", [r["id"] for r in top1] == [r["id"] for r in plain])
            config.RERANK_TOP_N = 50

            # 7) a model that raises must not break recall
            class Broken:
                def rerank(self, q, docs):
                    raise RuntimeError("boom")

            s._reranker = Broken()
            broken = s.search("support plan cost", limit=3, log=False, rerank=True)
            check("a failing reranker returns the plain results", [r["id"] for r in broken] == [r["id"] for r in plain])

            check("the atom written first is still retrievable", s.get_by_id(first["id"]) is not None)
            s.close()
    finally:
        config.RERANK_MODEL, config.RERANK_TOP_N = old_model, old_top

    print("=" * 60)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
