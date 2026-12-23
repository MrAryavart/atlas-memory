#!/usr/bin/env python3
"""ATLAS retrieval ablation — FTS only vs vector only vs hybrid vs thoughts gate.

Runs on a fresh throwaway DB seeded with a deterministic synthetic corpus
(generic, fictional, no personal data). Produces the numbers quoted in
BENCHMARKS.md so anyone can reproduce them:

    python scripts/atlas-bench.py

Metrics: Recall@1, Recall@5, MRR over 40 queries (20 lexical, 20 paraphrased)
against 20 gold facts + 10 identifier facts + 300 auto-generated distractors. Then the proactive
"thoughts" gate: 20 relevant contexts + 20 irrelevant ones — how often does it
deliver the right atom, and how often does it stay silent?
"""
from __future__ import annotations

import argparse
import os
import random
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# (fact, lexical query, paraphrase query) — lexical shares words with the fact,
# paraphrase deliberately shares almost none.
GOLD = [
    ("The deployment pipeline runs every Tuesday and Friday at 03:00 UTC.",
     "deployment pipeline schedule", "when do releases go out"),
    ("Acme's enterprise plan costs $499 per month with unlimited seats.",
     "enterprise plan cost", "what do big customers pay"),
    ("The support team answers tickets within four business hours.",
     "support ticket response time", "how fast does help reply"),
    ("Invoices are issued on the first business day of each month.",
     "invoice issue date", "when do customers get billed"),
    ("The staging database is reset every Sunday night.",
     "staging database reset", "how often is the test data wiped"),
    ("Refunds are processed to the original payment method within ten days.",
     "refund processing time", "how long does money come back"),
    ("The mobile app supports offline mode for up to 72 hours.",
     "offline mode limit", "can the phone app work without internet"),
    ("API rate limits are 600 requests per minute per key.",
     "API rate limit requests", "how many calls can a client make quickly"),
    ("Backups are encrypted with AES-256 and stored in two regions.",
     "backup encryption regions", "where are copies kept and how are they secured"),
    ("The onboarding call lasts 45 minutes and covers workspace setup.",
     "onboarding call duration", "what happens on the first training session"),
    ("Office parking permits cost $30 per quarter for staff.",
     "parking permit price", "how much do employees pay to park"),
    ("The analytics dashboard refreshes every 15 minutes.",
     "dashboard refresh interval", "how fresh are the charts"),
    ("New features ship behind a beta flag for two weeks first.",
     "beta flag rollout", "do updates go to everyone at once"),
    ("The CRM syncs contacts nightly at midnight local time.",
     "CRM contact sync time", "when does the address book update"),
    ("Training sessions are recorded and available for 90 days.",
     "training recording retention", "how long can people rewatch lessons"),
    ("Account managers handle no more than 40 customers each.",
     "account manager caseload", "how many clients does each rep look after"),
    ("Bug reports marked critical are fixed within 24 hours.",
     "critical bug fix window", "how fast do severe defects get repaired"),
    ("The company holiday party is held on the second Friday of December.",
     "holiday party date", "when is the winter celebration"),
    ("Security audits happen annually in March.",
     "security audit timing", "how often are systems checked for safety"),
    ("The London office moved to 14 Finsbury Square in 2025.",
     "London office address", "where is the UK branch located"),
]

NOUNS = ["inventory", "warehouse", "shipping", "catalog", "supplier", "invoice", "vendor",
         "facility", "fleet", "portal", "toolkit", "module", "pipeline", "queue", "ledger",
         "schedule", "calendar", "ticket", "report", "archive"]
VERBS = ["tracks", "stores", "mirrors", "organises", "validates", "summarises", "reports",
         "publishes", "exports", "imports", "labels", "archives", "queues", "drains"]
THINGS = ["monthly summaries", "quarterly totals", "annual registries", "draft notes",
          "retry logs", "sorted batches", "clean copies", "review flags", "raw exports",
          "merged records", "stale entries", "audit trails"]
PLACES = ["north region", "east depot", "central hub", "south yard", "west annex",
          "second floor", "main campus", "remote cluster"]


ID_GOLD = [
    ("Ticket NET-4471 is owned by the billing team.", "NET-4471"),
    ("Order PO-20931 ships from the east depot.", "PO-20931"),
    ("Model XR-550 replaced the older XR-400 sensor.", "XR-550"),
    ("Bug 88213 was fixed in release 4.2.0.", "88213"),
    ("Customer account 5512-Z migrated to the new billing system.", "5512-Z"),
    ("The contract C-2024-118 renews in June.", "C-2024-118"),
    ("Room B-212 is booked for training on Mondays.", "B-212"),
    ("Part SKU 90871 is discontinued.", "90871"),
    ("Server node eu-west-3 handles failover.", "eu-west-3"),
    ("Policy HR-07 covers remote work allowances.", "HR-07"),
]


def distractors(n: int = 300, seed: int = 7):
    rng = random.Random(seed)
    out = []
    for i in range(n):
        out.append(
            f"The {rng.choice(NOUNS)} {rng.choice(VERBS)} {rng.choice(THINGS)} "
            f"for the {rng.choice(PLACES)} and keeps them for {rng.randint(2, 200)} days."
        )
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--limit", type=int, default=5)
    ap.add_argument("--out", default="", help="write JSON results here")
    args = ap.parse_args()

    import json
    from atlas_memory.store import AtlasStore
    from atlas_memory import thoughts as T

    tmp = tempfile.mkdtemp(prefix="atlas-bench-")
    os.environ["ATLAS_DB_PATH"] = os.path.join(tmp, "bench.db")
    os.environ["ATLAS_MEMORY_DIR"] = os.path.join(tmp, "memory")
    s = AtlasStore().open()

    gold_ids = {}
    for fact, _, _ in GOLD:
        a = s.put(fact, kind="fact", veracity="stated", source_ref="bench:gold", importance=0.6,
                  dedup=False)
        gold_ids[fact] = a["id"]
    for d in distractors():
        s.put(d, kind="fact", veracity="tool", source_ref="bench:distractor", importance=0.5,
              dedup=False)

    queries = []
    for fact, kw, pp in GOLD:
        queries.append(("lexical", kw, gold_ids[fact]))
        queries.append(("paraphrase", pp, gold_ids[fact]))
    for fact, ident in ID_GOLD:
        a = s.put(fact, kind="fact", veracity="stated", source_ref="bench:id", importance=0.6,
                  dedup=False)
        gold_ids[fact] = a["id"]
        queries.append(("identifier", ident, a["id"]))

    def evaluate(name, **kw):
        r1 = r5 = 0
        rr = 0.0
        per_kind = {}
        for kind, q, gold in queries:
            hits = s.search(q, limit=args.limit, log=False, **kw)
            ids = [h["id"] for h in hits]
            pk = per_kind.setdefault(kind, {"n": 0, "r1": 0, "r5": 0, "rr": 0.0})
            pk["n"] += 1
            if gold in ids:
                rank = ids.index(gold) + 1
                rr += 1.0 / rank
                pk["rr"] += 1.0 / rank
                if rank <= 1:
                    r1 += 1
                    pk["r1"] += 1
                if rank <= 5:
                    r5 += 1
                    pk["r5"] += 1
        n = len(queries)
        res = {"mode": name, "recall@1": round(r1 / n, 3), "recall@5": round(r5 / n, 3),
               "mrr": round(rr / n, 3),
               "by_kind": {k: {"recall@1": round(v["r1"] / v["n"], 3),
                               "mrr": round(v["rr"] / v["n"], 3)} for k, v in per_kind.items()}}
        print(f"{name:28s} R@1={res['recall@1']:.3f} R@5={res['recall@5']:.3f} MRR={res['mrr']:.3f} "
              f"| " + " ".join(f"{k}:R1={v['recall@1']:.2f}" for k, v in res["by_kind"].items()))
        return res

    def baseline(name, order):
        """Query-independent baseline: the top-N atoms by some fixed ordering."""
        top = [r["id"] for r in s.conn.execute(
            f"SELECT id FROM atoms WHERE merged_into IS NULL ORDER BY {order} LIMIT ?", (args.limit,))]
        r1 = r5 = 0
        rr = 0.0
        for kind, q, gold in queries:
            if gold in top:
                rank = top.index(gold) + 1
                rr += 1.0 / rank
                if rank <= 1:
                    r1 += 1
                if rank <= 5:
                    r5 += 1
        n = len(queries)
        res = {"mode": name, "recall@1": round(r1 / n, 3), "recall@5": round(r5 / n, 3),
               "mrr": round(rr / n, 3)}
        print(f"{name:28s} R@1={res['recall@1']:.3f} R@5={res['recall@5']:.3f} MRR={res['mrr']:.3f}")
        return res

    print(f"corpus: {len(GOLD)} gold + {len(ID_GOLD)} identifier + {len(distractors())} distractors ({len(GOLD) + len(ID_GOLD) + len(distractors())} atoms), {len(queries)} queries")
    rows = [
        evaluate("fts (BM25 only)", mode="fts"),
        evaluate("vec (cosine only)", mode="vec"),
        evaluate("hybrid (RRF+importance)", mode="hybrid"),
        evaluate("hybrid + feedback", mode="hybrid", feedback=True),
        baseline("baseline: recency (latest 5)", "created_at DESC"),
        baseline("baseline: importance (top 5)", "importance DESC"),
    ]

    # --- thoughts gate -----------------------------------------------------
    relevant_ctx = [pp for _, _, pp in GOLD]
    irrelevant_ctx = [
        "what is the capital of a country in the southern hemisphere",
        "explain how a refrigerator compressor works",
        "who won the football match last weekend",
        "write a short poem about autumn leaves",
        "how do you convert kilograms to pounds",
        "what time is sunrise in the mountains",
        "describe the water cycle in three sentences",
        "how does a bicycle gear shifter operate",
        "what are the rules of chess castling",
        "give me a recipe for vegetable soup",
        "how deep is the deepest ocean trench",
        "why do stars twinkle at night",
        "what is the boiling point of water at altitude",
        "how do birds migrate across continents",
        "what causes a rainbow to form after rain",
        "how is paper recycled in a mill",
        "what is the history of the printing press",
        "how do tides relate to the moon",
        "what is photosynthesis in simple terms",
        "how does a suspension bridge bear weight",
    ]
    delivered = 0
    correct = 0
    reloaded_thoughts = []
    pp_to_gold = {pp: gold_ids[fact] for fact, _, pp in GOLD}
    for q in relevant_ctx:
        s.conn.execute("DELETE FROM thought_log")
        s.conn.commit()
        t = T.consider(s, q)
        if t:
            delivered += 1
            if t["atom_id"] == pp_to_gold[q]:
                correct += 1
            reloaded_thoughts.append(t["atom_id"])
    false_pos = 0
    for q in irrelevant_ctx:
        s.conn.execute("DELETE FROM thought_log")
        s.conn.commit()
        if T.consider(s, q):
            false_pos += 1

    print(f"\nthoughts gate: relevant delivered={delivered}/{len(relevant_ctx)} "
          f"correct={correct} irrelevant delivered={false_pos}/{len(irrelevant_ctx)}")
    summary = {"retrieval": rows,
               "thoughts": {"relevant": len(relevant_ctx), "delivered": delivered,
                            "correct": correct,
                            "irrelevant": len(irrelevant_ctx), "false_positives": false_pos}}
    if args.out:
        with open(args.out, "w") as f:
            json.dump(summary, f, indent=2)
        print("wrote", args.out)
    s.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
