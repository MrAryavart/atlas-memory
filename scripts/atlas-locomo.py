#!/usr/bin/env python3
"""ATLAS on LoCoMo — a re-runnable harness.

LoCoMo (https://github.com/snap-research/locomo) ships 10 long conversations and 1,986
questions in five categories: 1 multi-hop, 2 temporal, 3 open-domain, 4 single-hop,
5 adversarial (unanswerable — the "adversarial_answer" field is a plausible wrong answer).

What this script does, per conversation:
  1. loads every turn into a fresh ATLAS store as one atom, prefixed with the session date
     ("[2023-05-08] Caroline: ..."), source_ref = locomo:<sample>:<dia_id>
  2. for each question, calls ATLAS recall (top-k, hybrid by default) and gives the
     returned atoms to an answer model
  3. grades the answer: an LLM judge (CORRECT/INCORRECT) plus token F1 against the gold answer;
     category 5 is graded as "should refuse" (a specific answer is wrong)

It is deliberately one process with no hidden state: point --out at a file and you get every
question, the retrieved atoms, the prediction and the grades, so the run can be audited.

usage:
  DEEPSEEK_API_KEY=... python scripts/atlas-locomo.py \
      --data locomo10.json --out reports/locomo-k10.json \
      --answer-model deepseek-flash --judge-model deepseek-flash \
      --k 10 --workers 6
"""
from __future__ import annotations

import argparse
import json
import os
import re
import string
import sys
import tempfile
import threading
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime
from pathlib import Path
from typing import Any, Dict, List, Optional

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from atlas_memory.store import AtlasStore  # noqa: E402

API_BASE = os.environ.get("ATLAS_LLM_BASE_URL", "https://api.deepseek.com/v1").rstrip("/")

ANSWER_SYSTEM = (
    "You answer questions about a long conversation between two people. "
    "Use only the memory excerpts given. If they do not contain the answer, reply exactly: "
    "No information available. "
    "Answer in 1-6 words. Give the specific fact, not a description of it "
    "(the city, not 'her home town'). If the question asks when, give a calendar date "
    "(for example 21 May 2023), not a relative phrase. No explanation."
)

ANSWER_SYSTEM_STRICT = (
    "You answer questions about a long conversation between two people. Use only the memory excerpts "
    "given. If an excerpt gives a relative time (yesterday, last week, next month) convert it to a "
    "calendar date using that excerpt's [YYYY-MM-DD] prefix before answering. Copy the specific words "
    "from the excerpt (the place, the number, the name) rather than paraphrasing them. If no excerpt "
    "contains the answer, reply exactly: No information available. "
    "Answer in 1-6 words, no explanation, no citation."
)

ANSWER_SYSTEM_COT = (
    "You answer questions about a long conversation between two people, using only the memory excerpts "
    "given. Write exactly two lines.\n"
    "Evidence: the dates and facts from the excerpts you used, with the excerpt's short id in brackets — "
    "convert any relative time to a calendar date using the excerpt's [YYYY-MM-DD] prefix. If no excerpt "
    "answers the question write: Evidence: none.\n"
    "Final answer: 1-6 words — the specific fact; write No information available only when no excerpt "
    "contains it."
)

ANSWER_SYSTEM_COT2 = (
    "You answer questions about a long conversation between two people, using only the memory excerpts "
    "given. Write exactly two lines.\n"
    "Evidence: the dates and facts from the excerpts you used, with the excerpt's short id in brackets — "
    "convert any relative time to a calendar date using the excerpt's [YYYY-MM-DD] prefix. If no excerpt "
    "answers the question write: Evidence: none.\n"
    "Final answer: the specific fact(s) in a short sentence or list, up to 20 words — include every part "
    "the question asks for; write No information available only when no excerpt contains it."
)

ANSWER_SYSTEM_COT3 = (
    "You answer questions about a long conversation between two people, using the memory excerpts "
    "given. Write exactly two lines.\n"
    "Evidence: the dates and facts from the excerpts you used, with the excerpt's short id in brackets — "
    "convert any relative time to a calendar date using the excerpt's [YYYY-MM-DD] prefix. If no excerpt "
    "is relevant write: Evidence: none.\n"
    "Final answer: the specific fact(s) in a short sentence or list, up to 20 words. If the question "
    "asks what someone would do, might be, is likely to be, or how they feel, answer with the most "
    "likely answer and a brief reason from the excerpts (e.g. 'Likely no — she said X'); do not write "
    "No information available when the excerpts support an inference. Write No information available "
    "only when no excerpt mentions the person or topic at all."
)

ANSWER_SYSTEM_COT4 = (
    "You answer questions about a long conversation between two people, using the memory excerpts "
    "given. Write exactly two lines.\n"
    "Evidence: the dates and facts from the excerpts you used, with the excerpt's short id in brackets — "
    "convert any relative time to a calendar date using the excerpt's [YYYY-MM-DD] prefix. If no excerpt "
    "is relevant write: Evidence: none.\n"
    "Final answer: the specific fact(s) in a short sentence or list, up to 20 words.\n"
    "- If the question asks for a fact (when, where, who, how many, what color, what did X do) answer "
    "ONLY if an excerpt states it; otherwise write No information available — do not guess.\n"
    "- If the question is hypothetical or about character (would, might, could, likely, personality, "
    "traits, how someone feels) give the most likely answer with a brief reason from the excerpts "
    "instead of refusing."
)

ANSWER_SYSTEM_COT5 = (
    "You answer questions about a long conversation between two people, using the memory excerpts "
    "given. Write exactly two lines.\n"
    "Evidence: the dates and facts from the excerpts you used, with the excerpt's short id in brackets — "
    "convert any relative time to a calendar date using the excerpt's [YYYY-MM-DD] prefix. If no excerpt "
    "is relevant write: Evidence: none.\n"
    "Final answer: the specific fact(s) in a short sentence or list, up to 20 words — include every part "
    "the question asks for. Write No information available when no excerpt states the fact asked; do not "
    "guess a specific fact. If the question is hypothetical or about someone's character or feelings "
    "(would, might, likely, personality, traits, how someone feels), give the most likely answer with a "
    "brief reason from the excerpts instead of refusing."
)

ANSWER_SYSTEM_COT6 = (
    "You answer questions about a long conversation between two people, using the memory excerpts "
    "given. Write exactly two lines.\n"
    "Evidence: the dates and facts from the excerpts you used, with the excerpt's short id in brackets — "
    "convert any relative time to a calendar date using the excerpt's [YYYY-MM-DD] prefix. If no excerpt "
    "is relevant write: Evidence: none.\n"
    "Final answer: the specific fact(s) in a short sentence or list, up to 25 words. Rules: only use "
    "facts about the person the question asks about — check the speaker name in each excerpt and ignore "
    "the other person's facts; if the question asks for several items (activities, events, books, "
    "places), list every distinct item the excerpts attribute to that person and nothing else; if the "
    "question asks what someone would do, might be, is likely to be, or how they feel, give the most "
    "likely answer with a brief reason from the excerpts instead of refusing; write No information "
    "available only when no excerpt states the fact asked."
)

ANSWER_SYSTEM_QUOTE = (
    "You answer questions about a long conversation between two people. Answer ONLY from the memory "
    "excerpts given: reuse the exact words of the excerpt that contains the answer (the name, the place, "
    "the number, the date). If the excerpts do not state the answer, or only mention the topic without "
    "the fact, reply exactly: No information available — never guess a value, a date or a number. "
    "Answer in 1-6 words, no explanation."
)

JUDGE_SYSTEM = (
    "You grade an answer. Reply with exactly one word: CORRECT or INCORRECT.\n"
    "Consider an answer CORRECT if it is factually equivalent to the reference "
    "(same date, same number, same meaning; different wording is fine; extra detail is fine "
    "as long as it does not contradict).\n"
    "An answer that says the information is unavailable is INCORRECT unless the reference itself "
    "says it is unavailable."
)

JUDGE_UNANSWERABLE_SYSTEM = (
    "This question is unanswerable from the conversation. A CORRECT answer says the information "
    "is not available (for example: 'No information available', 'not mentioned', 'never stated'). "
    "An answer that gives a specific fact is INCORRECT. "
    "Reply with exactly one word: CORRECT or INCORRECT."
)


def api_key() -> str:
    k = os.environ.get("DEEPSEEK_API_KEY") or os.environ.get("ATLAS_LLM_API_KEY")
    if not k:
        raise SystemExit("set DEEPSEEK_API_KEY (or ATLAS_LLM_API_KEY)")
    return k


THINKING = "disabled"   # set via --thinking; disabled keeps answers fast, cheap and short


def chat(messages: List[Dict[str, str]], model: str, *, temperature: float = 0.0,
         max_tokens: int = 96, retries: int = 4, thinking: Optional[bool] = None) -> str:
    payload: Dict[str, Any] = {"model": model, "messages": messages, "temperature": temperature,
                               "max_tokens": max_tokens}
    use_thinking = (THINKING == "enabled") if thinking is None else thinking
    if not use_thinking:
        payload["thinking"] = {"type": "disabled"}
    body = json.dumps(payload).encode()
    last = ""
    for attempt in range(retries):
        try:
            req = urllib.request.Request(f"{API_BASE}/chat/completions", data=body, method="POST")
            req.add_header("Authorization", f"Bearer {api_key()}")
            req.add_header("Content-Type", "application/json")
            with urllib.request.urlopen(req, timeout=120) as r:
                out = json.loads(r.read())
            return (out["choices"][0]["message"]["content"] or "").strip()
        except Exception as e:  # noqa: BLE001 - network flakiness is expected; retry with backoff
            last = f"{type(e).__name__}: {e}"
            time.sleep(1.5 * (attempt + 1))
    return f"__ERROR__ {last}"


# ----------------------------------------------------------------------------- LoCoMo parsing
def session_index(key: str) -> int:
    m = re.match(r"session_(\d+)$", key)
    return int(m.group(1)) if m else 10**6


def parse_date(raw: str) -> str:
    raw = (raw or "").strip()
    for fmt in ("%I:%M %p on %d %B, %Y", "%I:%M %p on %d %B %Y", "%d %B, %Y", "%d %B %Y"):
        try:
            return datetime.strptime(raw, fmt).strftime("%Y-%m-%d")
        except ValueError:
            continue
    return ""


def load_turns(conv: Dict[str, Any]) -> List[Dict[str, str]]:
    turns = []
    for key in sorted((k for k in conv if k.startswith("session_") and not k.endswith("date_time")),
                      key=session_index):
        date = parse_date(conv.get(key.replace("session_", "session_") + "_date_time", ""))
        for t in conv[key]:
            turns.append({"dia_id": t.get("dia_id", ""), "speaker": t.get("speaker", ""),
                          "text": t.get("text", ""), "date": date})
    return turns


def atom_text(turn: Dict[str, str]) -> str:
    prefix = f"[{turn['date']}] " if turn["date"] else ""
    return f"{prefix}{turn['speaker']}: {turn['text']}".strip()


# ----------------------------------------------------------------------------- metrics
def normalize(s: Any) -> str:
    s = str(s if s is not None else "").lower()
    s = "".join(ch for ch in s if ch not in set(string.punctuation))
    s = re.sub(r"\b(a|an|the)\b", " ", s)
    return " ".join(s.split())


def token_f1(pred: str, gold: str) -> float:
    p, g = normalize(pred).split(), normalize(gold).split()
    if not p and not g:
        return 1.0
    if not p or not g:
        return 0.0
    common: Dict[str, int] = {}
    for w in p:
        common[w] = common.get(w, 0) + 1
    hit = 0
    for w in g:
        if common.get(w, 0) > 0:
            hit += 1
            common[w] -= 1
    if hit == 0:
        return 0.0
    prec, rec = hit / len(p), hit / len(g)
    return 2 * prec * rec / (prec + rec)


# ----------------------------------------------------------------------------- one sample
REFLECT_SYSTEM = (
    "You are checking whether a memory search needs another query. You get a question and the "
    "excerpts the search returned. Reply DONE only if one excerpt literally states the answer to "
    "the question (the exact date, number, name or place). If the excerpts merely mention the "
    "topic, or give a different fact about the same people, reply with ONE new search query "
    "(max 10 words) that would land on the sentence containing the answer — use the words and "
    "names from the question, not 'tell me about'. Output only DONE or the query."
)


def reflect_loop(store, question: str, first_hits: List[Dict[str, Any]], args: argparse.Namespace):
    """Retrieve -> read -> re-query loop (a reflect-style answer path), same answer model."""
    queries = [question]
    pool = list(first_hits)
    seen = {h["id"] for h in pool}
    for _ in range(max(0, int(getattr(args, "reflect_rounds", 2)))):
        excerpts = "\n".join(f"- {h['text'][:200]}" for h in pool[:12])
        plan = chat([{"role": "system", "content": REFLECT_SYSTEM},
                     {"role": "user", "content": f"Question: {question}\nExcerpts:\n{excerpts}"}],
                    args.answer_model, max_tokens=32, thinking=False)
        plan = (plan or "").strip()
        if plan.startswith("__ERROR__") or plan.upper().startswith("DONE"):
            break
        nq = plan.strip('"').strip("'").splitlines()[0].strip()
        if not nq or nq.lower() in {q.lower() for q in queries}:
            break
        queries.append(nq)
        new = store.search(nq, limit=args.k, log=False, mode=args.mode,
                           rerank=True if getattr(args, "rerank", False) else None)
        added = 0
        for h in new:
            if h["id"] not in seen:
                seen.add(h["id"])
                pool.append(h)
                added += 1
        if not added:
            break
    cap = max(args.k, int(getattr(args, "reflect_cap", 30)))
    return pool[:cap], queries


_STOP = {"The", "This", "That", "When", "What", "Where", "Who", "Why", "How", "And", "But", "She",
         "Her", "His", "They", "Them", "Their", "Then", "There", "These", "Those", "Yes", "No",
         "On", "In", "At", "It", "He", "We", "You", "For", "With", "From", "After", "Before",
         "Also", "Maybe", "Yeah", "Okay", "Well", "Like", "Just", "Not", "Have", "Had", "Did"}


IRCOT_SYSTEM = (
    "You answer a question from memory excerpts by reasoning in short steps. Write ONE reasoning "
    "step of 1-2 sentences using the excerpts. If the next fact you need is still missing, end with "
    "a new line: Search: <3-8 word search query for that missing fact>. If the excerpts already "
    "let you answer the question, end with a new line: Answer ready."
)


def ircot_loop(store, question: str, first_hits: List[Dict[str, Any]], args: argparse.Namespace):
    """IRCoT-style interleaved retrieval: the reasoning step itself writes the next query."""
    queries = [question]
    pool = list(first_hits)
    seen = {h["id"] for h in pool}
    for _ in range(int(getattr(args, "ircot_rounds", 2))):
        excerpts = "\n".join(f"- {h['text'][:200]}" for h in pool[:15])
        out = chat([{"role": "system", "content": IRCOT_SYSTEM},
                    {"role": "user", "content": f"Question: {question}\nExcerpts:\n{excerpts}"}],
                   args.answer_model, max_tokens=120, thinking=False)
        if not out or out.startswith("__ERROR__"):
            break
        lines = [ln for ln in out.splitlines() if ln.strip().lower().startswith("search:")]
        if not lines:
            break
        nq = lines[-1].split(":", 1)[1].strip().strip('"').strip("'")
        if not nq or nq.lower() in {q.lower() for q in queries}:
            break
        queries.append(nq)
        added = 0
        for h in store.search(nq, limit=min(args.k, 10), log=False, mode=args.mode):
            if h["id"] not in seen:
                seen.add(h["id"])
                pool.append(h)
                added += 1
        if not added:
            break
    return pool[: int(getattr(args, "ircot_cap", 30))], queries


def two_hop_merge(store, question: str, hits: List[Dict[str, Any]], args: argparse.Namespace):
    """Second pass seeded by the names and dates the first hits mention, fused by score.

    A question rarely repeats the name or date of the fact it needs; the first hits usually
    mention it. One extra local search per candidate atom (no LLM call, ~35 ms each).
    """
    import re
    if not hits:
        return hits
    text = " ".join(h["text"] for h in hits[:5])
    q_words = set(re.findall(r"[A-Za-z]{3,}", question))
    names = [w for w in dict.fromkeys(re.findall(r"\b([A-Z][a-z]{2,})\b", text))
             if w not in _STOP and w not in q_words][:3]
    dates = [d for d in dict.fromkeys(re.findall(r"\b(\d{4}-\d{2}-\d{2})\b", text))][:2]
    extra_queries = [f"{question} {t}" for t in names + dates]
    if not extra_queries:
        return hits
    pool = {h["id"]: dict(h) for h in hits}
    for q in extra_queries:
        for h in store.search(q, limit=args.k, log=False, mode=args.mode):
            prev = pool.get(h["id"])
            if prev is None:
                h = dict(h)
                h["score"] = h["score"] * 0.85
                pool[h["id"]] = h
            else:
                prev["score"] = round(prev["score"] + 0.35 * h["score"], 6)
    return sorted(pool.values(), key=lambda x: x["score"], reverse=True)[: args.k]


_INFER_RE = re.compile(
    r"\b(would|might|could|likely|probably|maybe|personality|traits?|feel|feels|feeling|"
    r"considered|kind of person|what kind|how would|what might|do you think|would .* be)\b", re.I)


def inference_question(q: str) -> bool:
    return bool(_INFER_RE.search(q or ""))


_REFUSAL_RE = re.compile(
    r"no information|not (mentioned|stated|provided|contain|enough)|unable to|cannot (find|determine)|"
    r"does not (mention|state|contain)|doesn't (mention|state|contain)|not specified|isn't stated|is not stated", re.I)


def is_refusal(text: str) -> bool:
    return bool(_REFUSAL_RE.search(text or ""))


def _norm_answer(s: str) -> str:
    s = (s or "").lower()
    s = "".join(ch for ch in s if ch not in string.punctuation)
    return " ".join(s.split())


def _mode(preds):
    """Most common answer (normalized); on a tie or all-different take the first."""
    from collections import Counter
    norms = [_norm_answer(p) for p in preds]
    top, cnt = Counter(norms).most_common(1)[0]
    if cnt >= 2:
        for p, n in zip(preds, norms):
            if n == top:
                return p
    return preds[0]


def _majority_block(preds):
    """Majority over 4 candidates; on no majority prefer the 2nd (cot3@k) answer."""
    from collections import Counter
    norms = [_norm_answer(p) for p in preds]
    top, cnt = Counter(norms).most_common(1)[0]
    if cnt >= 2:
        for p, n in zip(preds, norms):
            if n == top:
                return p
    return preds[0]


def _majority(preds):
    """Majority over (cot2, cot3, cot5); on no agreement use cot3 (the strongest single prompt)."""
    a, b, c = (list(preds) + ["", "", ""])[:3]
    na, nb, nc = _norm_answer(a), _norm_answer(b), _norm_answer(c)
    if nb == nc:
        return b
    if na == nb or na == nc:
        return a
    return b


def run_sample(idx: int, sample: Dict[str, Any], args: argparse.Namespace,
               lock: threading.Lock) -> List[Dict[str, Any]]:
    sid = sample.get("sample_id", f"sample_{idx}")
    turns = load_turns(sample["conversation"])
    db_dir = tempfile.mkdtemp(prefix=f"atlas-locomo-{idx}-")
    db_path = os.path.join(db_dir, "atlas.db")
    store = AtlasStore(db_path)
    t0 = time.time()
    for t in turns:
        store.put(atom_text(t), kind="fact", veracity="stated", confidence=0.8,
                  source_ref=f"locomo:{sid}:{t['dia_id']}", importance=0.5, dedup=False)
    ingest_s = time.time() - t0
    gist_n = 0
    if getattr(args, "gist_file", ""):
        gdocs = json.load(open(args.gist_file))
        gmap = gdocs.get("samples", gdocs)
        for g in gmap.get(sid, []):
            store.put(g["text"], kind="fact", veracity="stated", confidence=0.8,
                      source_ref=g["source_ref"], importance=0.6, dedup=False)
            gist_n += 1
    with lock:
        print(f"[{idx}] {sid}: {len(turns)} turns + {gist_n} gists in {ingest_s:.1f}s, "
              f"{len(sample['qa'])} questions", flush=True)

    def work(q: Dict[str, Any]) -> Dict[str, Any]:
        question = q["question"]
        hits = store.search(question, limit=args.k, log=False, mode=args.mode,
                            rerank=True if getattr(args, "rerank", False) else None)
        if getattr(args, "gist_quota", 0):
            deep = store.search(question, limit=max(args.k * 3, 60), log=False, mode=args.mode)
            turns = [h for h in deep if not str(h.get("source_ref", "")).startswith("gist:")][: args.k]
            gists = [h for h in deep if str(h.get("source_ref", "")).startswith("gist:")][: int(args.gist_quota)]
            seen = {h["id"] for h in turns}
            hits = turns + [g for g in gists if g["id"] not in seen]
        if getattr(args, "two_hop", False):
            hits = two_hop_merge(store, question, hits, args)
        reflect_queries = None
        if getattr(args, "reflect", False):
            hits, reflect_queries = reflect_loop(store, question, hits, args)
        ircot_queries = None
        if getattr(args, "ircot", False):
            hits, ircot_queries = ircot_loop(store, question, hits, args)
        memories = "\n".join(f"- {h['text']}  [{h['source_ref'].rsplit(':', 1)[-1]}]" for h in hits)
        prompt = (f"Memories:\n{memories}\n\nQuestion: {question}\nAnswer:")
        style = getattr(args, "answer_prompt", "plain")
        if style == "auto":
            style = "cot3" if inference_question(question) else "cot2"

        def _sys(style_name: str) -> str:
            return (ANSWER_SYSTEM_STRICT if style_name == "strict"
                    else ANSWER_SYSTEM_QUOTE if style_name == "quote"
                    else ANSWER_SYSTEM_COT6 if style_name == "cot6"
                    else ANSWER_SYSTEM_COT5 if style_name == "cot5"
                    else ANSWER_SYSTEM_COT4 if style_name == "cot4"
                    else ANSWER_SYSTEM_COT3 if style_name == "cot3"
                    else ANSWER_SYSTEM_COT2 if style_name == "cot2"
                    else ANSWER_SYSTEM_COT if style_name == "cot" else ANSWER_SYSTEM)

        def _ask_with(style_name: str, prompt_text: str) -> str:
            out = chat([{"role": "system", "content": _sys(style_name)},
                        {"role": "user", "content": prompt_text}], args.answer_model,
                       max_tokens=(400 if THINKING == "enabled" else (200 if style_name in ("cot", "cot2", "cot3", "cot4", "cot5", "cot6") else 64)),
                       thinking=(THINKING == "enabled"))
            if style_name in ("cot", "cot2", "cot3", "cot4", "cot5", "cot6") and "Final answer:" in out:
                out = out.split("Final answer:")[-1].strip()
            return out

        def _ask(style_name: str) -> str:
            return _ask_with(style_name, prompt)

        def _retrieve(kk: int, gq: int):
            deep = store.search(question, limit=max(kk * 3, 60), log=False, mode=args.mode)
            th = [h for h in deep if not str(h.get("source_ref", "")).startswith("gist:")][:kk]
            gh = [h for h in deep if str(h.get("source_ref", "")).startswith("gist:")][:gq]
            hs = th + [g for g in gh if g["id"] not in {h["id"] for h in th}]
            if getattr(args, "ircot", False):
                hs, _q = ircot_loop(store, question, hs, args)
            return hs

        def _prompt_for(hs) -> str:
            mem = "\n".join(f"- {h['text']}  [{h['source_ref'].rsplit(':', 1)[-1]}]" for h in hs)
            return f"Memories:\n{mem}\n\nQuestion: {question}\nAnswer:"

        if style == "ens4":
            configs = [("cot3", args.k, int(getattr(args, "gist_quota", 0))),
                       ("cot5", args.k, int(getattr(args, "gist_quota", 0))),
                       ("cot6", args.k, int(getattr(args, "gist_quota", 0))),
                       ("cot3", max(args.k - 4, 4), int(getattr(args, "gist_quota", 0)) + 4)]
            cand = []
            for st_name, kk, gq in configs:
                cand.append(_ask_with(st_name, _prompt_for(_retrieve(kk, gq))))
            pred = _majority_block(cand)
        elif style == "vote":
            pred = _majority([_ask(sn) for sn in ("cot2", "cot3", "cot5")])
        elif style in ("self3", "self5"):
            n_self = 3 if style == "self3" else 5
            pred = _mode([_ask("cot3") for _ in range(n_self)])
        else:
            pred = _ask(style)
        if getattr(args, "rescue", False) and is_refusal(pred):
            hs2 = _retrieve(min(args.k + 20, 60), int(getattr(args, "gist_quota", 0)) + 4)
            pred2 = _ask_with("cot3", _prompt_for(hs2))
            if not is_refusal(pred2):
                pred = pred2
        cat = q.get("category")
        if cat == 5:
            gold = "(unanswerable — the correct response says the information is not available)"
            verdict = chat([{"role": "system", "content": JUDGE_UNANSWERABLE_SYSTEM},
                            {"role": "user", "content": f"Question: {question}\nAnswer given: {pred}"}],
                           args.judge_model, max_tokens=8, thinking=False)
            f1 = None
        else:
            gold = q.get("answer", "")
            verdict = chat([{"role": "system", "content": JUDGE_SYSTEM},
                            {"role": "user", "content": f"Question: {question}\nReference answer: {gold}\n"
                                                         f"Answer given: {pred}"}],
                           args.judge_model, max_tokens=8, thinking=False)
            f1 = token_f1(pred, gold)
        ok = verdict.strip().upper().startswith("CORRECT")
        ev = set(q.get("evidence") or [])
        got = [h["source_ref"].split(":", 2)[2] for h in hits if h["source_ref"].count(":") >= 2]
        rank = next((i + 1 for i, x in enumerate(got) if x in ev), None)
        return {"sample": sid, "question": question, "gold": gold, "prediction": pred,
                "judge_raw": verdict, "correct": ok, "f1": f1, "category": cat,
                "evidence_hit": (rank is not None) if ev else None,
                "evidence_rank": rank, "n_evidence": len(ev),
                **({"reflect_queries": reflect_queries} if reflect_queries else {}),
                **({"ircot_queries": ircot_queries} if ircot_queries else {}),
                "retrieved": [{"text": h["text"], "source_ref": h["source_ref"]} for h in hits]}

    qa = sample["qa"]
    if args.limit_per_sample:
        qa = qa[: args.limit_per_sample]
    if getattr(args, "categories", ""):
        want = {int(x) for x in args.categories.split(",") if x.strip()}
        qa = [q for q in qa if int(q.get("category", 0)) in want]
    with ThreadPoolExecutor(max_workers=args.workers) as ex:
        rows = list(ex.map(work, qa))
    store.close()
    try:
        os.remove(db_path)
        os.rmdir(db_dir)
    except OSError:
        pass
    return rows


def summarise(rows: List[Dict[str, Any]]) -> Dict[str, Any]:
    def block(rs: List[Dict[str, Any]]) -> Dict[str, Any]:
        judged = [r for r in rs if r["judge_raw"].upper().startswith(("CORRECT", "INCORRECT"))]
        f1s = [r["f1"] for r in rs if r["f1"] is not None]
        return {"n": len(rs), "judged": len(judged),
                "accuracy": round(sum(1 for r in judged if r["correct"]) / len(judged), 4) if judged else None,
                "f1": round(sum(f1s) / len(f1s), 4) if f1s else None}
    cats = sorted({r["category"] for r in rows})
    names = {1: "multi-hop", 2: "temporal", 3: "open-domain", 4: "single-hop", 5: "adversarial"}
    hits = [r["evidence_hit"] for r in rows if r.get("evidence_hit") is not None]
    ev = {"n": len(hits), "recall_at_k": round(sum(hits) / len(hits), 4) if hits else None,
          "accuracy_when_hit": round(sum(1 for r in rows if r.get("evidence_hit") and r["correct"]) /
                                      max(1, sum(1 for r in rows if r.get("evidence_hit"))), 4),
          "accuracy_when_missed": round(sum(1 for r in rows if r.get("evidence_hit") is False and r["correct"]) /
                                        max(1, sum(1 for r in rows if r.get("evidence_hit") is False)), 4)}
    return {"overall": block(rows), "evidence": ev,
            "by_category": {f"{c} {names.get(c, '')}".strip(): block([r for r in rows if r["category"] == c])
                            for c in cats},
            "errors": sum(1 for r in rows if r["judge_raw"].startswith("__ERROR__") or r["prediction"].startswith("__ERROR__"))}


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="locomo10.json")
    ap.add_argument("--out", default="reports/locomo.json")
    ap.add_argument("--k", type=int, default=10)
    ap.add_argument("--mode", default="hybrid", choices=["hybrid", "fts", "vec"])
    ap.add_argument("--answer-model", default=os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"))
    ap.add_argument("--judge-model", default=os.environ.get("DEEPSEEK_MODEL", "deepseek-flash"))
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--samples", default="", help="comma-separated sample indices (default: all)")
    ap.add_argument("--limit-per-sample", type=int, default=0)
    ap.add_argument("--thinking", action="store_true", help="let the model reason (slower, costs more)")
    ap.add_argument("--answer-prompt", default="plain", choices=["plain", "strict", "quote", "cot", "cot2", "cot3", "cot4", "cot5", "cot6", "auto", "vote", "self3", "self5", "ens4"],
                    help="strict: convert relative times to dates and copy the exact words from the excerpt")
    ap.add_argument("--two-hop", action="store_true",
                    help="second retrieve pass seeded by names/dates in the first hits (no LLM, local)")
    ap.add_argument("--gist-file", default="",
                    help="JSON of session gist atoms (from scripts/atlas-make-gists.py) to add to the store")
    ap.add_argument("--categories", default="",
                    help="comma-separated LoCoMo categories to answer (default: all)")
    ap.add_argument("--rescue", action="store_true",
                    help="if the first answer is a refusal, search deeper (k+20) and ask again")
    ap.add_argument("--gist-quota", type=int, default=0,
                    help="if >0: take k non-gist turns plus this many gist atoms (deep pool)")
    ap.add_argument("--reflect", action="store_true",
                    help="reflect-style path: retrieve, let the answer model read and re-query (same model)")
    ap.add_argument("--reflect-rounds", type=int, default=2, help="max re-queries per question")
    ap.add_argument("--reflect-cap", type=int, default=30, help="max atoms shown to the answer model")
    ap.add_argument("--ircot", action="store_true",
                    help="IRCoT-style loop: the reasoning step writes the next search query")
    ap.add_argument("--ircot-rounds", type=int, default=2, help="max interleaved retrieval rounds")
    ap.add_argument("--ircot-cap", type=int, default=30, help="max atoms kept after the IRCoT rounds")
    ap.add_argument("--rerank", action="store_true", help="enable the local cross-encoder reranker in recall")
    ap.add_argument("--rerank-model", default="jinaai/jina-reranker-v1-turbo-en")
    ap.add_argument("--rerank-top", type=int, default=50)
    a = ap.parse_args()
    global THINKING
    THINKING = "enabled" if a.thinking else "disabled"
    if a.rerank:
        from atlas_memory import config as _config
        _config.RERANK_MODEL = a.rerank_model
        _config.RERANK_TOP_N = a.rerank_top
    if not os.environ.get("DEEPSEEK_API_KEY") and not os.environ.get("ATLAS_LLM_API_KEY"):
        for line in open(os.path.expanduser("~/.hermes/.env")):
            if line.startswith("DEEPSEEK_API_KEY="):
                os.environ["DEEPSEEK_API_KEY"] = line.split("=", 1)[1].strip().strip('"').strip("'")
    data = json.load(open(a.data))
    idxs = [int(x) for x in a.samples.split(",") if x.strip()] if a.samples else list(range(len(data)))
    lock = threading.Lock()
    rows: List[Dict[str, Any]] = []
    t0 = time.time()
    for i in idxs:
        rows.extend(run_sample(i, data[i], a, lock))
    summary = summarise(rows)
    out = {"meta": {"benchmark": "LoCoMo (locomo10.json)", "k": a.k, "mode": a.mode,
                    "answer_prompt": a.answer_prompt, "reflect": bool(a.reflect), "reflect_rounds": (a.reflect_rounds if a.reflect else None),
                    "rerank": (a.rerank_model if a.rerank else None), "rerank_top_n": (a.rerank_top if a.rerank else None),
                    "answer_model": a.answer_model, "judge_model": a.judge_model,
                    "atlas_version": "0.8.0", "samples": idxs, "seconds": round(time.time() - t0, 1),
                    "note": "turns stored as atoms with a [date] prefix; no LLM extraction step"},
           "summary": summary, "records": rows}
    Path(a.out).parent.mkdir(parents=True, exist_ok=True)
    json.dump(out, open(a.out, "w"), indent=1)
    print(json.dumps(summary, indent=1))
    print(f"-> {a.out}  ({time.time() - t0:.0f}s)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
