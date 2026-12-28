#!/usr/bin/env python3
"""Write one profile atom set per speaker from the session gists (RAPTOR-style abstraction layer).

Feeds the answer path for questions about character, beliefs, preferences and money that no single
turn states outright. Output uses the same shape as `atlas-make-gists.py` so `--gist-file` loads it.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
_spec = importlib.util.spec_from_file_location("atlas_locomo", Path(__file__).resolve().parent / "atlas-locomo.py")
L = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(L)

PROFILE_SYSTEM = (
    "You build a profile of one person from the notes about a long conversation between two people. "
    "Write 6-12 standalone bullets about this person covering what the notes support: background, "
    "work or study, family and pets, hobbies, values and beliefs, money or housing, health, "
    "preferences, goals and personality traits. Each bullet starts with '- '. Only state what the "
    "notes imply or state; if the notes never touch a topic, skip it. No preamble, no headings."
)


def speakers(conv, limit=6):
    names = Counter()
    for k, v in conv.items():
        if k.startswith("session_") and not k.endswith("date_time"):
            for t in v:
                n = (t.get("speaker") or "").strip()
                if n:
                    names[n] += 1
    return [n for n, _ in names.most_common(limit)]


def strip_bullet(line: str) -> str:
    s = line.strip()
    for pre in ("- ", "* ", "• "):
        if s.startswith(pre):
            s = s[len(pre):]
    if s[:2].rstrip(".").isdigit():
        s = s.split(" ", 1)[-1] if " " in s else s
    return s.strip()


def profile_one(job):
    sid, person, notes, model = job
    text = "\n".join(notes)
    out = L.chat([{"role": "system", "content": PROFILE_SYSTEM},
                  {"role": "user", "content": f"Person: {person}\nNotes:\n{text}"}],
                 model, max_tokens=500, thinking=False)
    atoms = []
    if out and not out.startswith("__ERROR__"):
        for i, ln in enumerate(out.splitlines()):
            b = strip_bullet(ln)
            if len(b) < 12:
                continue
            atoms.append({"text": f"[profile] {person}: {b}",
                          "source_ref": f"profile:{sid}:{person}:{i}"})
    return sid, person, atoms


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--data", default="/tmp/locomo10.json")
    ap.add_argument("--gists", default="/tmp/locomo-gists-all.json")
    ap.add_argument("--out", default="/tmp/locomo-profiles.json")
    ap.add_argument("--model", default="deepseek-flash")
    ap.add_argument("--workers", type=int, default=6)
    ap.add_argument("--samples", default="0,1,2,3,4,5,6,7,8,9")
    a = ap.parse_args()
    data = json.load(open(a.data))
    gists = json.load(open(a.gists)).get("samples", {})
    jobs = []
    for i in [int(x) for x in a.samples.split(",")]:
        sample = data[i]
        sid = sample.get("sample_id")
        notes = [g["text"] for g in gists.get(sid, [])]
        for person in speakers(sample["conversation"]):
            jobs.append((sid, person, notes, a.model))
    out = {}
    with ThreadPoolExecutor(max_workers=a.workers) as ex:
        for sid, person, atoms in ex.map(profile_one, jobs):
            out.setdefault(sid, []).extend(atoms)
            print(sid, person, len(atoms), "profile atoms", flush=True)
    json.dump({"samples": out}, open(a.out, "w"), indent=1)
    print({sid: len(v) for sid, v in out.items()}, "->", a.out)


if __name__ == "__main__":
    main()
