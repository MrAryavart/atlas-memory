#!/usr/bin/env python3
"""Generate session gist atoms (RAPTOR / observation-style summaries) for LoCoMo conversations.

One LLM call per session writes 1-10 standalone bullet facts (people, dates, numbers, events).
Each bullet becomes an atom beside the verbatim turns; `atlas-locomo.py --gist-file` loads them.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location("atlas_locomo", Path(__file__).resolve().parent / "atlas-locomo.py")
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)

GIST_SYSTEM = (
    "You write dense fact notes about one session of a long conversation between two people, for a "
    "memory system that must answer factual questions about it later. List every person, date "
    "(absolute calendar date), event, plan, item, quantity, place, preference and relationship "
    "stated in this session. One fact per line as a bullet starting with '- '. Keep the exact "
    "numbers and names. Do not infer or add anything that is not stated. At most 10 bullets."
)


def session_keys(conv):
    return sorted((k for k in conv if k.startswith("session_") and not k.endswith("date_time")),
                  key=lambda x: int(x.split("_")[1]))


def strip_bullet(line: str) -> str:
    s = line.strip()
    for pre in ("- ", "* ", "• "):
        if s.startswith(pre):
            s = s[len(pre):]
    if s[:2].rstrip(".").isdigit():
        s = s.split(" ", 1)[-1] if " " in s else s
    return s.strip()


def gist_session(job):
    sid, idx, date, turns, model = job
    text = "\n".join(f"{t['speaker']}: {t['text']}" for t in turns)
    out = L.chat([{"role": "system", "content": GIST_SYSTEM},
                  {"role": "user", "content": f"Session date: {date}\nTranscript:\n{text}"}],
                 model, max_tokens=400, thinking=False)
    atoms = []
    if out and not out.startswith("__ERROR__"):
        for i, ln in enumerate(out.splitlines()):
            b = strip_bullet(ln)
            if len(b) < 8:
                continue
            atoms.append({"text": f"[{date}] {b}" if date else b,
                          "source_ref": f"gist:{sid}:D{idx}:{i}"})
    return sid, atoms


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/locomo10.json")
    ap.add_argument("--samples", default="0,1,2")
    ap.add_argument("--out", default="/tmp/locomo-gists.json")
    ap.add_argument("--model", default="deepseek-flash")
    ap.add_argument("--workers", type=int, default=8)
    a = ap.parse_args()
    data = json.load(open(a.data))
    jobs = []
    for i in [int(x) for x in a.samples.split(",")]:
        sample = data[i]
        conv = sample["conversation"]
        sid = sample.get("sample_id")
        for k in session_keys(conv):
            idx = int(k.split("_")[1])
            date = L.parse_date(conv.get(k + "_date_time", ""))
            jobs.append((sid, idx, date, conv[k], a.model))
    out = {}
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        for sid, atoms in ex.map(gist_session, jobs):
            out.setdefault(sid, []).extend(atoms)
    json.dump({"samples": out}, open(a.out, "w"), indent=1)
    print({sid: len(v) for sid, v in out.items()}, "->", a.out)


if __name__ == "__main__":
    main()
