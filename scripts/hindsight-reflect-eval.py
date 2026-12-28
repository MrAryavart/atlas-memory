#!/usr/bin/env python3
"""Hindsight native answer path (`reflect`) on the same 497 head-to-head questions.

Same corpus, same judge (deepseek-flash, same prompt as the ATLAS harness) — only the answer
path differs: Hindsight's own reflect loop instead of recall + our ANSWER_SYSTEM prompt.
"""

import importlib.util
import json
import os
import sys
import time
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

spec = importlib.util.spec_from_file_location("locomo", "/home/milishiaj/atlas-memory-public/scripts/atlas-locomo.py")
L = importlib.util.module_from_spec(spec)
spec.loader.exec_module(L)

BASE = os.environ.get("H2H_BASE", "http://127.0.0.1:8899")
OUT = os.environ.get("H2H_OUT", "/home/milishiaj/hindsight-eval/hindsight-reflect.json")
WORKERS = int(os.environ.get("H2H_WORKERS", "4"))
MAX_TOKENS = int(os.environ.get("H2H_MAX_TOKENS", "1024"))
BUDGET = os.environ.get("H2H_BUDGET", "mid")


def reflect(bank, query, timeout=600):
    body = json.dumps({"query": query, "budget": BUDGET, "max_tokens": MAX_TOKENS}).encode()
    req = urllib.request.Request(f"{BASE}/v1/default/banks/{bank}/reflect", data=body, method="POST",
                                 headers={"Content-Type": "application/json"})
    t0 = time.perf_counter()
    with urllib.request.urlopen(req, timeout=timeout) as r:
        d = json.loads(r.read())
    return d.get("text", ""), (time.perf_counter() - t0) * 1000.0


def work(args):
    sample, q = args
    bank = "locomo-" + sample["sample_id"].lower()
    question = q["question"]
    try:
        txt, ms = reflect(bank, question)
    except Exception as e:  # noqa: BLE001
        return {"sample": sample["sample_id"], "question": question, "gold": q.get("answer", ""),
                "prediction": f"__ERROR__ {e}", "judge_raw": "", "correct": False, "f1": None,
                "category": q.get("category"), "seconds": None}
    pred = txt.strip().replace("\n", " ")[:400]
    cat = q.get("category")
    if cat == 5:
        gold = "(unanswerable — the correct response says the information is not available)"
        verdict = L.chat([{"role": "system", "content": L.JUDGE_UNANSWERABLE_SYSTEM},
                          {"role": "user", "content": f"Question: {question}\nAnswer given: {pred}"}],
                         "deepseek-flash", max_tokens=8, thinking=False)
        f1 = None
    else:
        gold = q.get("answer", "")
        verdict = L.chat([{"role": "system", "content": L.JUDGE_SYSTEM},
                          {"role": "user", "content": f"Question: {question}\nReference answer: {gold}\nAnswer given: {pred}"}],
                         "deepseek-flash", max_tokens=8, thinking=False)
        f1 = L.token_f1(pred, gold)
    return {"sample": sample["sample_id"], "question": question, "gold": gold, "prediction": pred,
            "judge_raw": verdict, "correct": verdict.strip().upper().startswith("CORRECT"),
            "f1": f1, "category": cat, "seconds": round(ms / 1000.0, 1)}


def main():
    data = json.load(open("/tmp/locomo10.json"))
    idxs = [int(x) for x in sys.argv[1].split(",")] if len(sys.argv) > 1 else [0, 1, 2]
    jobs = [(data[i], q) for i in idxs for q in data[i]["qa"]]
    with ThreadPoolExecutor(max_workers=WORKERS) as ex:
        rows = list(ex.map(work, jobs))
    def block(rs):
        j = [r for r in rs if str(r.get("judge_raw", "")).upper().startswith(("CORRECT", "INCORRECT"))]
        f1s = [r["f1"] for r in rs if r.get("f1") is not None]
        return {"n": len(rs), "judged": len(j),
                "accuracy": round(sum(1 for r in j if r["correct"]) / len(j), 4) if j else None,
                "f1": round(sum(f1s) / len(f1s), 4) if f1s else None}
    cats = sorted({r["category"] for r in rows})
    names = {1: "multi-hop", 2: "temporal", 3: "open-domain", 4: "single-hop", 5: "adversarial"}
    secs = [r["seconds"] for r in rows if r.get("seconds")]
    summary = {"overall": block(rows),
               "by_category": {f"{c} {names.get(c,'')}".strip(): block([r for r in rows if r["category"] == c]) for c in cats},
               "seconds_mean": round(sum(secs) / len(secs), 1) if secs else None,
               "errors": sum(1 for r in rows if str(r.get("prediction", "")).startswith("__ERROR__"))}
    out = {"meta": {"system": "hindsight 1.4.1 reflect", "budget": BUDGET, "max_tokens": MAX_TOKENS,
                    "judge": "deepseek-flash, ATLAS harness judge prompts", "samples": idxs, "workers": WORKERS},
           "summary": summary, "records": rows}
    Path(OUT).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
