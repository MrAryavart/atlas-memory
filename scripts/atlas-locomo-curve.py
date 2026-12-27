#!/usr/bin/env python3
"""Evidence-retrieval curve for LoCoMo: where does the gold evidence rank in ATLAS recall?

Re-ingests each conversation (same ingestion as scripts/atlas-locomo.py: turn -> atom with a
[date] prefix, dedup off), runs search(question, limit=50, log=False) per answerable question
(categories 1-4), and records the first rank at which an evidence dia_id appears.

Output: reports/locomo-evidence-curve.json  {recall_at: {...}, per_category: {...}}
"""
import argparse
import json
import os
import sys
import tempfile
import time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from atlas_memory.store import AtlasStore
import importlib.util
spec = importlib.util.spec_from_file_location("atlas_locomo", str(Path(__file__).resolve().parent / "atlas-locomo.py"))
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)

def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/locomo10.json")
    ap.add_argument("--out", default="reports/locomo-evidence-curve.json")
    ap.add_argument("--limit", type=int, default=50)
    ap.add_argument("--mode", default="hybrid")
    ap.add_argument("--rerank-model", default="")
    ap.add_argument("--rerank-top", type=int, default=50)
    ap.add_argument("--samples", default="")
    a = ap.parse_args()
    data = json.load(open(a.data))
    if a.samples:
        data = [data[int(i)] for i in a.samples.split(",") if i.strip()]
    KS = [1, 3, 5, 10, 20, 30, 50]
    recall = {k: 0 for k in KS}
    allhit = {k: 0 for k in KS}
    n = 0
    n_multi = 0
    per_cat = {}
    reranker = None
    if a.rerank_model:
        from fastembed.rerank.cross_encoder import TextCrossEncoder
        reranker = TextCrossEncoder(model_name=a.rerank_model)
    t0 = time.time()
    for idx, sample in enumerate(data):
        sid = sample.get("sample_id")
        turns = L.load_turns(sample["conversation"])
        db_dir = tempfile.mkdtemp(prefix=f"curve-{idx}-")
        store = AtlasStore(os.path.join(db_dir, "atlas.db"))
        for t in turns:
            store.put(L.atom_text(t), kind="fact", veracity="stated", confidence=0.8,
                      source_ref=f"locomo:{sid}:{t['dia_id']}", importance=0.5, dedup=False)
        for q in sample["qa"]:
            if q.get("category") == 5:
                continue
            ev = set(q.get("evidence") or [])
            if not ev:
                continue
            hits = store.search(q["question"], limit=a.limit, log=False, mode=a.mode)
            docs = [h for h in hits]
            if reranker is not None:
                head, tail = docs[:a.rerank_top], docs[a.rerank_top:]
                scores = list(reranker.rerank(q["question"], [h["text"] for h in head]))
                order = sorted(range(len(head)), key=lambda i: -scores[i])
                docs = [head[i] for i in order] + tail
            dia = [h["source_ref"].split(":", 2)[2] for h in docs]
            first = next((i + 1 for i, x in enumerate(dia) if x in ev), None)
            n += 1
            cat = q.get("category")
            c = per_cat.setdefault(cat, {"n": 0, **{f"r{k}": 0 for k in KS}})
            c["n"] += 1
            for k in KS:
                if first is not None and first <= k:
                    recall[k] += 1
                    c[f"r{k}"] += 1
            if len(ev) >= 2:
                n_multi += 1
                for k in KS:
                    if ev <= set(dia[:k]):
                        allhit[k] += 1
        store.close()
        print(f"[{idx}] {sid} done ({n} questions so far, {time.time()-t0:.0f}s)", flush=True)
    out = {"n": n, "n_multi": n_multi, "limit": a.limit, "mode": a.mode, "rerank_model": a.rerank_model,
           "recall_at": {k: round(recall[k] / n, 4) for k in KS},
           "all_evidence_retrieved_at": {k: round(allhit[k] / n_multi, 4) for k in KS} if n_multi else None,
           "per_category": {c: {"n": v["n"], **{k: round(v[f"r{k}"] / v["n"], 4) for k in KS}} for c, v in per_cat.items()},
           "seconds": round(time.time() - t0, 1)}
    Path(a.out).write_text(json.dumps(out, indent=1))
    print(json.dumps({k: v for k, v in out.items() if k != "per_category"}, indent=1))

if __name__ == "__main__":
    main()
