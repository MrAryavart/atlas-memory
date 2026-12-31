#!/usr/bin/env python3
"""Probe: HippoRAG-style graph arm — temporal + entity edges, Personalized PageRank, RRF fusion.

No LLM calls. Seeds the walk with the top hybrid hits, walks one/two hops over atom edges, and
fuses the PageRank ordering with the hybrid ordering. Reports evidence recall@20 baseline vs fused.
"""

from __future__ import annotations

import importlib.util
import json
import os
import re
import sys
import tempfile
import time

import numpy as np

_HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, os.path.dirname(_HERE))
spec = importlib.util.spec_from_file_location("L", os.path.join(_HERE, "atlas-locomo.py"))
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)
from atlas_memory.store import AtlasStore  # noqa: E402

STOP = {"The", "This", "That", "When", "What", "Where", "Who", "Why", "How", "And", "But", "She", "Her",
        "His", "They", "Them", "Their", "Then", "There", "These", "Those", "Yes", "No", "On", "In",
        "At", "It", "He", "We", "You", "For", "With", "From", "After", "Before", "Also", "Maybe",
        "Yeah", "Okay", "Well", "Like", "Just", "Not", "Have", "Had", "Did", "But", "Wow", "Oh"}


def dia_key(source_ref: str):
    # locomo:<sid>:D<session>:<turn>
    parts = source_ref.split(":")
    if len(parts) >= 4 and parts[2].startswith("D") and parts[2][1:].isdigit():
        return int(parts[2][1:]), int(parts[3])
    return -1, 0


def build_graph(atoms):
    n = len(atoms)
    W = np.zeros((n, n), dtype=np.float32)
    keys = [dia_key(a["source_ref"]) for a in atoms]
    # temporal: consecutive turns in the same session, plus +-2 with smaller weight
    order = sorted(range(n), key=lambda i: keys[i])
    for pos, i in enumerate(order):
        for off, wt in ((1, 1.0), (2, 0.4)):
            if pos + off < len(order):
                j = order[pos + off]
                if keys[j][0] == keys[i][0]:
                    W[i, j] += wt
                    W[j, i] += wt
    # entity: chain consecutive mentions of the same name / date token
    last = {}
    for i, a in enumerate(atoms):
        toks = set(re.findall(r"\b([A-Z][a-z]{2,})\b", a["text"])) - STOP
        toks |= set(re.findall(r"\b(\d{4}-\d{2}-\d{2})\b", a["text"]))
        for t in toks:
            p = last.get(t)
            if p is not None:
                W[i, p] += 0.7
                W[p, i] += 0.7
            last[t] = i
    np.fill_diagonal(W, 0.0)
    deg = W.sum(axis=1)
    deg[deg == 0] = 1.0
    return W, deg


def ppr(W, deg, seeds, alpha=0.15, iters=25):
    n = W.shape[0]
    s = np.zeros(n, dtype=np.float32)
    for i in seeds:
        s[i] = 1.0
    s /= max(s.sum(), 1e-6)
    p = s.copy()
    for _ in range(iters):
        p = alpha * s + (1 - alpha) * (W.T @ (p / deg))
    return p


def main():
    data = json.load(open("/tmp/locomo10.json"))
    idxs = [int(x) for x in (sys.argv[1].split(",") if len(sys.argv) > 1 else ["0", "1", "2"])]
    out = {"samples": idxs, "rows": [], "summary": {}}
    t0 = time.time()
    for idx in idxs:
        sample = data[idx]
        sid = sample.get("sample_id")
        turns = L.load_turns(sample["conversation"])
        db = os.path.join(tempfile.mkdtemp(prefix="atlas-graph-"), "a.db")
        store = AtlasStore(db)
        for t in turns:
            store.put(L.atom_text(t), kind="fact", veracity="stated", confidence=0.8,
                      source_ref=f"locomo:{sid}:{t['dia_id']}", importance=0.5, dedup=False)
        atoms = [dict(r) for r in store.conn.execute(
            "SELECT id, text, source_ref FROM atoms ORDER BY rowid").fetchall()]
        pos = {a["id"]: i for i, a in enumerate(atoms)}
        W, deg = build_graph(atoms)
        for q in sample["qa"]:
            ev = set(q.get("evidence") or [])
            hits20 = store.search(q["question"], limit=20, log=False)
            hits50 = store.search(q["question"], limit=50, log=False)
            got_base = {h["source_ref"].split(":", 2)[2] for h in hits20}
            base_hit = bool(ev and (ev & got_base))
            base_all = bool(ev and ev <= got_base)
            seeds = [pos[h["id"]] for h in hits50[:5] if h["id"] in pos]
            fused = hits20
            if seeds:
                p = ppr(W, deg, seeds)
                ppr_rank = {atoms[i]["id"]: r + 1 for r, i in enumerate(np.argsort(-p)[:50])}
                hyb_rank = {h["id"]: r + 1 for r, h in enumerate(hits50)}
                cand = set(ppr_rank) | set(hyb_rank)
                scored = sorted(((1.0 / (60 + hyb_rank.get(c, 999)) + 1.0 / (60 + ppr_rank.get(c, 999)), c)
                                 for c in cand), reverse=True)[:20]
                fused = [store.get_by_id(c) for _, c in scored]
            got_fused = {store.get_by_id(h["id"])["source_ref"].split(":", 2)[2] for h in fused}
            out["rows"].append({"sample": sid, "category": q.get("category"), "base_hit": base_hit,
                                "fused_hit": bool(ev and (ev & got_fused)),
                                "base_all": base_all, "fused_all": bool(ev and ev <= got_fused),
                                "n_ev": len(ev)})
        store.close()
        print(f"[{idx}] {sid} done ({len(atoms)} atoms)", flush=True)
    rows = out["rows"]
    ans = [r for r in rows if r["category"] in (1, 2, 3, 4)]
    mh = [r for r in ans if r["category"] == 1]
    def frac(rs, key):
        return round(sum(1 for r in rs if r[key]) / len(rs), 4) if rs else None
    out["summary"] = {"n": len(rows),
                      "recall20_base": frac(ans, "base_hit"), "recall20_fused": frac(ans, "fused_hit"),
                      "alle@20_base": frac([r for r in ans if r["n_ev"] >= 2], "base_all"),
                      "alle@20_fused": frac([r for r in ans if r["n_ev"] >= 2], "fused_all"),
                      "multihop_base": frac(mh, "base_hit"), "multihop_fused": frac(mh, "fused_hit"),
                      "multihop_all_base": frac([r for r in mh if r["n_ev"] >= 2], "base_all"),
                      "multihop_all_fused": frac([r for r in mh if r["n_ev"] >= 2], "fused_all"),
                      "seconds": round(time.time() - t0, 1)}
    json.dump(out, open("/tmp/graph_probe.json", "w"), indent=1)
    print(json.dumps(out["summary"], indent=1))


if __name__ == "__main__":
    main()
