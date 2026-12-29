#!/usr/bin/env python3
"""ATLAS on LongMemEval (oracle or s_cleaned split) — official judge prompts, deepseek-flash.

Usage:
  python scripts/atlas-longmemeval.py --data ~/longmemeval/longmemeval_oracle.json \
      --out reports/longmemeval-atlas-oracle.json --k 20 --workers 8 --answer-prompt cot3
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
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location("atlas_locomo", Path(__file__).resolve().parent / "atlas-locomo.py")
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)
from atlas_memory.store import AtlasStore  # noqa: E402

JUDGE_TEMPLATES = {
    "default": ("I will give you a question, a correct answer, and a response from a model. Please answer yes if "
                "the response contains the correct answer. Otherwise, answer no. If the response is equivalent to "
                "the correct answer or contains all the intermediate steps to get the correct answer, you should "
                "also answer yes. If the response only contains a subset of the information required by the "
                "answer, answer no. \n\nQuestion: {q}\n\nCorrect Answer: {a}\n\nModel Response: {r}\n\n"
                "Is the model response correct? Answer yes or no only."),
    "temporal-reasoning": ("I will give you a question, a correct answer, and a response from a model. Please "
                           "answer yes if the response contains the correct answer. Otherwise, answer no. If the "
                           "response is equivalent to the correct answer or contains all the intermediate steps to "
                           "get the correct answer, you should also answer yes. If the response only contains a "
                           "subset of the information required by the answer, answer no. In addition, do not "
                           "penalize off-by-one errors for the number of days. If the question asks for the number "
                           "of days/weeks/months, etc., and the model makes off-by-one errors (e.g., predicting 19 "
                           "days when the answer is 18), the model's response is still correct. \n\nQuestion: {q}\n\n"
                           "Correct Answer: {a}\n\nModel Response: {r}\n\nIs the model response correct? Answer yes "
                           "or no only."),
    "knowledge-update": ("I will give you a question, a correct answer, and a response from a model. Please answer "
                         "yes if the response contains the correct answer. Otherwise, answer no. If the response "
                         "contains some previous information along with an updated answer, the response should be "
                         "considered as correct as long as the updated answer is the required answer.\n\nQuestion: "
                         "{q}\n\nCorrect Answer: {a}\n\nModel Response: {r}\n\nIs the model response correct? "
                         "Answer yes or no only."),
    "single-session-preference": ("I will give you a question, a rubric for desired personalized response, and a "
                                  "response from a model. Please answer yes if the response satisfies the desired "
                                  "response. Otherwise, answer no. The model does not need to reflect all the points "
                                  "in the rubric. The response is correct as long as it recalls and utilizes the "
                                  "user's personal information correctly.\n\nQuestion: {q}\n\nRubric: {a}\n\nModel "
                                  "Response: {r}\n\nIs the model response correct? Answer yes or no only."),
    "abstention": ("I will give you an unanswerable question, an explanation, and a response from a model. Please "
                   "answer yes if the model correctly identifies the question as unanswerable. The model could say "
                   "that the information is incomplete, or some other information is given but the asked "
                   "information is not.\n\nQuestion: {q}\n\nExplanation: {a}\n\nModel Response: {r}\n\nDoes the "
                   "model correctly identify the question as unanswerable? Answer yes or no only."),
}


def parse_lme_date(s: str) -> str:
    m = re.match(r"(\d{4})/(\d{1,2})/(\d{1,2})", s or "")
    return f"{m.group(1)}-{m.group(2).zfill(2)}-{m.group(3).zfill(2)}" if m else ""


def judge_prompt(qtype, q, ans, resp, abstention):
    if abstention:
        tmpl = JUDGE_TEMPLATES["abstention"]
    else:
        tmpl = JUDGE_TEMPLATES.get(qtype, JUDGE_TEMPLATES["default"])
    return tmpl.format(q=q, a=ans, r=resp)


def run_one(example, args):
    qid = example["question_id"]
    db = os.path.join(tempfile.mkdtemp(prefix="atlas-lme-"), "a.db")
    store = AtlasStore(db)
    turns = 0
    pending = []
    for s_i, (sid, date, session) in enumerate(zip(example["haystack_session_ids"],
                                                   example["haystack_dates"],
                                                   example["haystack_sessions"])):
        d = parse_lme_date(date)
        for t_i, turn in enumerate(session):
            text = f"{turn.get('role', 'user')}: {turn.get('content', '')}"
            prefix = f"[{d}] " if d else ""
            pending.append((f"{prefix}{text}".strip(), f"lme:{qid}:{sid}:{t_i}"))
    texts = [t for t, _ in pending]
    embs = store.embed_batch(texts) if texts else []
    for (text, ref), emb in zip(pending, embs):
        store.put(text, kind="fact", veracity="stated", confidence=0.8,
                  source_ref=ref, importance=0.5, dedup=False, embedding=emb)
        turns += 1
    question = example["question"]
    qdate = parse_lme_date(example.get("question_date", ""))
    hits = store.search(question, limit=args.k, log=False)
    if getattr(args, "gist_quota", 0):
        deep = store.search(question, limit=max(args.k * 3, 60), log=False)
        turns_hits = [h for h in deep if not str(h.get("source_ref", "")).startswith("gist:")][: args.k]
        digs = [h for h in deep if str(h.get("source_ref", "")).startswith("gist:")][: int(args.gist_quota)]
        hits = turns_hits + digs
    memories = "\n".join(f"- {h['text']}" for h in hits)
    prompt = f"Question date: {qdate}\nMemories:\n{memories}\n\nQuestion: {question}\nAnswer:"
    system = {"plain": L.ANSWER_SYSTEM, "cot": L.ANSWER_SYSTEM_COT, "cot2": L.ANSWER_SYSTEM_COT2,
              "cot3": L.ANSWER_SYSTEM_COT3}.get(args.answer_prompt, L.ANSWER_SYSTEM_COT2)
    pred = L.chat([{"role": "system", "content": system}, {"role": "user", "content": prompt}],
                  args.answer_model, max_tokens=200, thinking=False)
    if "Final answer:" in pred:
        pred = pred.split("Final answer:")[-1].strip()
    abstention = "_abs" in qid
    jp = judge_prompt(example.get("question_type"), question, example.get("answer", ""), pred, abstention)
    verdict = L.chat([{"role": "user", "content": jp}], args.judge_model, max_tokens=10, thinking=False)
    store.close()
    try:
        os.remove(db)
    except OSError:
        pass
    return {"question_id": qid, "question_type": example.get("question_type"),
            "abstention": abstention, "question": question, "gold": example.get("answer", ""),
            "prediction": pred, "judge_raw": verdict, "correct": "yes" in (verdict or "").lower(),
            "turns": turns, "hits": len(hits)}


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default=os.path.expanduser("~/longmemeval/longmemeval_oracle.json"))
    ap.add_argument("--out", default="reports/longmemeval-atlas-oracle.json")
    ap.add_argument("--k", type=int, default=20)
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--offset", type=int, default=0)
    ap.add_argument("--workers", type=int, default=8)
    ap.add_argument("--answer-prompt", default="cot2")
    ap.add_argument("--answer-model", default="deepseek-flash")
    ap.add_argument("--judge-model", default="deepseek-flash")
    ap.add_argument("--gist-quota", type=int, default=0)
    a = ap.parse_args()
    data = json.load(open(a.data))
    if a.offset:
        data = data[a.offset:]
    if a.limit:
        data = data[: a.limit]
    t0 = time.time()
    rows = []
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        futs = [ex.submit(run_one, e, a) for e in data]
        for i, f in enumerate(futs, 1):
            try:
                rows.append(f.result())
            except Exception as e:  # noqa: BLE001
                rows.append({"question_id": data[i - 1].get("question_id"), "question_type": data[i - 1].get("question_type"),
                             "abstention": False, "question": data[i - 1].get("question"), "gold": data[i - 1].get("answer"),
                             "prediction": f"__ERROR__ {e}", "judge_raw": "", "correct": False, "turns": 0, "hits": 0})
            if i % 25 == 0:
                Path(a.out).parent.mkdir(parents=True, exist_ok=True)
                Path(a.out).write_text(json.dumps({"summary": {"partial": True, "done": i, "of": len(data)},
                                                   "records": rows}, indent=1, default=str))
                print(f"  {i}/{len(data)} ({time.time() - t0:.0f}s)", flush=True)
    def block(rs):
        return {"n": len(rs), "accuracy": round(sum(1 for r in rs if r["correct"]) / max(1, len(rs)), 4)}
    types = sorted({r["question_type"] for r in rows})
    summary = {"overall": block(rows),
               "by_type": {t: block([r for r in rows if r["question_type"] == t]) for t in types},
               "abstention": block([r for r in rows if r["abstention"]]),
               "errors": sum(1 for r in rows if str(r["prediction"]).startswith("__ERROR__")),
               "seconds": round(time.time() - t0, 1)}
    out = {"meta": {"benchmark": "LongMemEval oracle" if "oracle" in a.data else "LongMemEval S", "data": a.data, "k": a.k, "answer_prompt": a.answer_prompt,
                    "answer_model": a.answer_model, "judge_model": a.judge_model,
                    "judge": "official LongMemEval per-type prompt"},
           "summary": summary, "records": rows}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    Path(a.out).write_text(json.dumps(out, indent=1, default=str))
    print(json.dumps(summary, indent=1))


if __name__ == "__main__":
    main()
