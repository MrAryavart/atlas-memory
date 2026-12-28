#!/usr/bin/env python3
"""Matched head-to-head: ATLAS memory vs a local Hindsight server on LoCoMo.

Same corpus (locomo10.json), same answer model (deepseek-flash), same answer prompt
(ANSWER_SYSTEM from scripts/atlas-locomo.py), same judge (deepseek-flash), and both systems are
limited to a comparable context budget: ATLAS returns k=20 conversation turns (~0.6k tokens),
Hindsight returns facts up to max_tokens=1024 (~15 facts). The memory layer is the only difference.

Hindsight is run from its own server (hindsight-api, default local embedder + local cross-encoder
reranker, LLM provider deepseek -> model deepseek-flash). Recall is called with budget="mid".
The reranker scores 60 candidates (HINDSIGHT_API_RERANKER_MAX_CANDIDATES=60) because the default
300 candidates take ~1 minute per query on this CPU; the rest of the pipeline is as shipped.

Usage:
  python scripts/hindsight-eval.py ingest --base http://127.0.0.1:8899 --data locomo10.json
  python scripts/hindsight-eval.py recall-cache --base http://127.0.0.1:8899 --data locomo10.json --samples 0,1,2
  python scripts/hindsight-eval.py answer --data locomo10.json --samples 0,1,2 --out reports/hindsight-h2h.json
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import os
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location("atlas_locomo", Path(__file__).resolve().parent / "atlas-locomo.py")
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)


def _post(base, path, body, timeout=900):
    req = urllib.request.Request(base + path, data=json.dumps(body).encode(), method="POST",
                                 headers={"Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as r:
            return r.status, json.loads(r.read())
    except urllib.error.HTTPError as e:
        return e.code, e.read().decode()[:400]


def _get(base, path, timeout=60):
    with urllib.request.urlopen(base + path, timeout=timeout) as r:
        return json.loads(r.read())


def bank_of(sample):
    return f"locomo-{sample['sample_id']}".lower().replace("_", "-")


def session_keys(conv):
    return sorted((k for k in conv if k.startswith("session_") and not k.endswith("date_time")),
                  key=lambda x: int(x.split("_")[1]))


def ingest_one(base, idx, sample):
    conv = sample["conversation"]
    sid = sample["sample_id"]
    bank = bank_of(sample)
    names = sorted({t.get("speaker", "") for k in session_keys(conv) for t in conv[k]})
    ctx = ("A long conversation between two friends (" + ", ".join(names) +
           "). Each line is prefixed with the speaker's name; facts about them are world facts.")
    items = []
    for k in session_keys(conv):
        content = "\n".join(f"{t['speaker']}: {t['text']}" for t in conv[k])
        items.append({"content": content, "timestamp": L.parse_date(conv.get(k + "_date_time", "")),
                      "context": ctx, "document_id": f"{sid}-{k}"})
    t0 = time.time()
    st, r = _post(base, f"/v1/default/banks/{bank}/memories", {"items": items, "async": True})
    if st != 200:
        return {"idx": idx, "sid": sid, "bank": bank, "error": f"retain {st}: {r}"}
    while True:
        time.sleep(15)
        ops = _get(base, f"/v1/default/banks/{bank}/operations?limit=200")["operations"]
        if not [o for o in ops if o.get("status") in ("pending", "running", "queued")]:
            st = _get(base, f"/v1/default/banks/{bank}/stats")
            return {"idx": idx, "sid": sid, "bank": bank, "sessions": len(items),
                    "seconds": round(time.time() - t0, 1),
                    "failed": st.get("failed_operations"), "nodes": st.get("total_nodes"),
                    "types": st.get("nodes_by_fact_type")}


def cmd_ingest(a):
    data = json.load(open(a.data))
    idxs = [int(x) for x in a.samples.split(",")] if a.samples else list(range(len(data)))
    out = []
    with ThreadPoolExecutor(max_workers=len(idxs)) as ex:
        for r in ex.map(lambda i: ingest_one(a.base, i, data[i]), idxs):
            out.append(r)
            print(json.dumps(r, default=str)[:400], flush=True)


def cmd_recall_cache(a):
    data = json.load(open(a.data))
    idxs = [int(x) for x in a.samples.split(",")] if a.samples else list(range(len(data)))
    cache = json.load(open(a.cache)) if os.path.exists(a.cache) else {}
    n = 0
    for i in idxs:
        s = data[i]
        bank = bank_of(s)
        for q in s["qa"]:
            key = f"{bank}|{q['question']}"
            if key in cache:
                continue
            body = {"query": q["question"], "budget": a.budget, "max_tokens": a.max_tokens}
            t0 = time.perf_counter()
            try:
                st, r = _post(a.base, f"/v1/default/banks/{bank}/memories/recall", body, timeout=600)
                texts = [str(x.get("text", "")) for x in (r.get("results") or [])] if st == 200 else []
                ms = round((time.perf_counter() - t0) * 1000.0, 1)
            except Exception as e:  # noqa: BLE001
                texts, ms = [], None
                print("recall error", e, flush=True)
            cache[key] = {"texts": texts, "ms": ms}
            n += 1
            if n % 25 == 0:
                json.dump(cache, open(a.cache, "w"))
                print(f"  {n} recalled", flush=True)
        json.dump(cache, open(a.cache, "w"))
        print(f"[{s['sample_id']}] cached {len(cache)}", flush=True)


def cmd_answer(a):
    data = json.load(open(a.data))
    idxs = [int(x) for x in a.samples.split(",")] if a.samples else list(range(len(data)))
    cache = json.load(open(a.cache)) if os.path.exists(a.cache) else {}

    def work(args):
        sample, q = args
        bank = bank_of(sample)
        question = q["question"]
        ent = cache.get(f"{bank}|{question}")
        if ent is None:
            return {"sample": sample["sample_id"], "question": question, "gold": q.get("answer", ""),
                    "prediction": "__ERROR__ no cached recall", "judge_raw": "", "correct": False,
                    "f1": None, "category": q.get("category"), "n_results": 0, "recall_ms": None}
        texts = [t.strip() for t in ent.get("texts", []) if t.strip()]
        memories = "\n".join(f"- {t}" for t in texts)
        prompt = f"Memories:\n{memories}\n\nQuestion: {question}\nAnswer:"
        pred = L.chat([{"role": "system", "content": L.ANSWER_SYSTEM},
                       {"role": "user", "content": prompt}], a.answer_model, max_tokens=64, thinking=False)
        cat = q.get("category")
        if cat == 5:
            gold = "(unanswerable — the correct response says the information is not available)"
            verdict = L.chat([{"role": "system", "content": L.JUDGE_UNANSWERABLE_SYSTEM},
                              {"role": "user", "content": f"Question: {question}\nAnswer given: {pred}"}],
                             a.judge_model, max_tokens=8, thinking=False)
            f1 = None
        else:
            gold = q.get("answer", "")
            verdict = L.chat([{"role": "system", "content": L.JUDGE_SYSTEM},
                              {"role": "user", "content": f"Question: {question}\nReference answer: {gold}\nAnswer given: {pred}"}],
                             a.judge_model, max_tokens=8, thinking=False)
            f1 = L.token_f1(pred, gold)
        return {"sample": sample["sample_id"], "question": question, "gold": gold, "prediction": pred,
                "judge_raw": verdict, "correct": verdict.strip().upper().startswith("CORRECT"),
                "f1": f1, "category": cat, "n_results": len(texts),
                "recall_ms": ent.get("ms"), "context_chars": sum(len(t) for t in texts)}

    jobs = [(data[i], q) for i in idxs for q in data[i]["qa"]]
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        rows = list(ex.map(work, jobs))
    def block(rs):
        j = [r for r in rs if str(r.get("judge_raw", "")).upper().startswith(("CORRECT", "INCORRECT"))]
        f1s = [r["f1"] for r in rs if r.get("f1") is not None]
        return {"n": len(rs), "judged": len(j),
                "accuracy": round(sum(1 for r in j if r["correct"]) / len(j), 4) if j else None,
                "f1": round(sum(f1s) / len(f1s), 4) if f1s else None}
    cats = sorted({r["category"] for r in rows})
    names = {1: "multi-hop", 2: "temporal", 3: "open-domain", 4: "single-hop", 5: "adversarial"}
    lat = [r["recall_ms"] for r in rows if r.get("recall_ms")]
    summary = {"overall": block(rows),
               "by_category": {f"{c} {names.get(c,'')}".strip(): block([r for r in rows if r["category"] == c]) for c in cats},
               "recall_ms_mean": round(sum(lat) / len(lat), 1) if lat else None,
               "errors": sum(1 for r in rows if str(r.get("prediction", "")).startswith("__ERROR__"))}
    out = {"meta": {"system": "hindsight 1.4.1 (recall, budget %s, max_tokens %d)" % (a.budget, a.max_tokens),
                    "answer_model": a.answer_model, "judge_model": a.judge_model,
                    "prompt": "ANSWER_SYSTEM (scripts/atlas-locomo.py)", "samples": idxs},
           "summary": summary, "records": rows}
    Path(a.out).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(summary, indent=1))
    print("->", a.out)


def main():
    ap = argparse.ArgumentParser()
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_ing = sub.add_parser("ingest")
    p_ing.add_argument("--base", default="http://127.0.0.1:8899")
    p_ing.add_argument("--data", default="locomo10.json")
    p_ing.add_argument("--samples", default="")

    p_rc = sub.add_parser("recall-cache")
    p_rc.add_argument("--base", default="http://127.0.0.1:8899")
    p_rc.add_argument("--data", default="locomo10.json")
    p_rc.add_argument("--samples", default="")
    p_rc.add_argument("--cache", default="hindsight-recall-cache.json")
    p_rc.add_argument("--budget", default="mid")
    p_rc.add_argument("--max-tokens", type=int, default=1024)

    p_ans = sub.add_parser("answer")
    p_ans.add_argument("--data", default="locomo10.json")
    p_ans.add_argument("--samples", default="")
    p_ans.add_argument("--cache", default="hindsight-recall-cache.json")
    p_ans.add_argument("--out", default="reports/hindsight-h2h.json")
    p_ans.add_argument("--budget", default="mid")
    p_ans.add_argument("--max-tokens", type=int, default=1024)
    p_ans.add_argument("--answer-model", default="deepseek-flash")
    p_ans.add_argument("--judge-model", default="deepseek-flash")
    p_ans.add_argument("--workers", type=int, default=8)

    args = ap.parse_args()
    {"ingest": cmd_ingest, "recall-cache": cmd_recall_cache, "answer": cmd_answer}[args.cmd](args)


if __name__ == "__main__":
    main()
