#!/usr/bin/env python3
"""Does ATLAS's extraction stage lose evidence?  LoCoMo turns through the real extractor.

Two stores are built from one LoCoMo conversation:
  A. raw turns as atoms (what scripts/atlas-locomo.py does — the published numbers)
  B. the same turns passed through ExtractionPipeline in blocks (the shipped memory path)

Both are asked the same questions; an evidence turn counts as *found* when a returned
atom shares >= 60% of its content words with it (the identical rule in both arms).

Usage:
  python scripts/atlas-extraction-eval.py --data locomo10.json --samples 0 --block 25
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import re
import sys
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

_spec = importlib.util.spec_from_file_location("atlas_locomo", Path(__file__).resolve().parent / "atlas-locomo.py")
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)

from atlas_memory.extraction import ExtractionPipeline, LLMClient  # noqa: E402
from atlas_memory.store import AtlasStore  # noqa: E402

STOP = set(
    "a an the and or of to in on for with is was were are be been being i you he she they we it its this that "
    "at by from as but not have has had do does did so if then than about there here what when where who whom "
    "which would could should will can".split()
)


def content_words(text: str) -> set:
    return {w for w in re.findall(r"[a-z0-9']+", (text or "").lower()) if len(w) > 2 and w not in STOP}


def shares_evidence(atom_text: str, evidence_text: str, thr: float = 0.6) -> bool:
    e = content_words(evidence_text)
    if not e:
        return False
    a = content_words(atom_text)
    return (len(a & e) / len(e)) >= thr


def evaluate(store, qa, k: int) -> dict:
    n = hit = 0
    for q in qa:
        if q.get("category") == 5 or not q.get("evidence"):
            continue
        ev = [EVIDENCE[e] for e in q["evidence"] if e in EVIDENCE]
        rows = store.search(q["question"], limit=k, log=False, mode="hybrid")
        n += 1
        if any(shares_evidence(r["text"], e) for r in rows for e in ev):
            hit += 1
    return {"n": n, "found": hit, "recall": round(hit / n, 4) if n else 0.0}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/locomo10.json")
    ap.add_argument("--samples", default="0")
    ap.add_argument("--block", type=int, default=25, help="turns per extraction call")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--model", default="deepseek-flash")
    ap.add_argument("--out", default="reports/locomo-extraction-eval.json")
    a = ap.parse_args()

    global EVIDENCE
    data = json.load(open(a.data))
    samples = [data[int(i)] for i in a.samples.split(",") if i.strip()]
    llm = LLMClient(base_url=L.API_BASE, api_key=L.api_key(), model=a.model)

    out = {"k": a.k, "block": a.block, "model": a.model, "samples": {}}
    for s in samples:
        sid = s.get("sample_id")
        turns = L.load_turns(s["conversation"])
        EVIDENCE = {}
        for key, val in s["conversation"].items():
            if key.startswith("session_") and not key.endswith("date_time"):
                for t in val:
                    EVIDENCE[t.get("dia_id", "")] = t.get("text", "")
        qa = s["qa"]

        # A) raw turns
        t0 = time.time()
        db_a = os.path.join(tempfile.mkdtemp(prefix="ext-raw-"), "a.db")
        sa = AtlasStore(db_path=db_a).open()
        for t in turns:
            sa.put(L.atom_text(t), kind="fact", veracity="stated", confidence=0.8,
                   source_ref=f"locomo:{sid}:{t['dia_id']}", importance=0.5, dedup=False)
        raw = evaluate(sa, qa, a.k)
        sa.close()
        raw_s = time.time() - t0

        # B) production extraction
        t0 = time.time()
        db_b = os.path.join(tempfile.mkdtemp(prefix="ext-llm-"), "b.db")
        sb = AtlasStore(db_path=db_b).open()
        pipe = ExtractionPipeline(sb, llm)
        calls = 0
        for start in range(0, len(turns), a.block):
            block = turns[start:start + a.block]
            body = "\n".join(f"[{t['date']}] {t['speaker']}: {t['text']}" for t in block)
            r = pipe.extract([{"role": "user", "content": body}],
                             source_ref=f"locomo:{sid}:block{start // a.block}")
            calls += 1
        ext = evaluate(sb, qa, a.k)
        stats = sb.stats()
        ext_atoms = stats.get("atoms", stats) if isinstance(stats, dict) else stats
        sb.close()
        ext_s = time.time() - t0

        out["samples"][sid] = {
            "turns": len(turns), "questions": raw["n"], "extraction_calls": calls,
            "raw": {**raw, "seconds": round(raw_s, 1)},
            "extracted": {**ext, "seconds": round(ext_s, 1), "atoms": ext_atoms},
            "recall_delta": round(ext["recall"] - raw["recall"], 4),
        }
        print(json.dumps(out["samples"][sid], indent=1, default=str), flush=True)

    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1, default=str))
    print("->", a.out)


if __name__ == "__main__":
    main()
