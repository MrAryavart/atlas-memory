#!/usr/bin/env python3
"""ATLAS correction loop — a wrong fact becomes a superseding atom + a ledger row.

The gap this closes: ATLAS's review_queue handles *incoming* atoms, but nothing
turned a *failed recall* (a wrong answer the user corrected) into a durable fix.
Every correction here:

  1. verifies the wrong atom exists,
  2. writes a NEW atom with supersedes=<wrong_id> (recall hides the old one,
     include_superseded=True still reaches it), tagged "correction",
  3. appends a row to the corrections ledger so a later pass can ask which
     skill / note / doc produced the bad answer and patch the source.

The ledger is the input to the weekly "wrong answers become PRs" pass — the
mechanism borrowed from Gorgias Cortex / Slite Agent in the 2026-10-23
company-brains carousel.

Usage
-----
    # list candidates for a wrong fact (pick the id yourself)
    atlas-correct.py --find "plan monthly price"

    # record a correction against a specific atom
    atlas-correct.py --atom at_123 --text "The plan is $99/mo" --reason "quoted $89 to a customer"

    # ledger views
    atlas-correct.py --list                 # all corrections, newest first
    atlas-correct.py --open                 # corrections not yet marked source-patched
    atlas-correct.py --mark-patched c_ab12cd34 [--note "patched BUILD_BRIEF.md"]

Interpreter: this must run under an interpreter that has sqlite_vec (ATLAS
imports it at module scope). The PM generation venv does:

    ~/.hermes/installs/*/environments/*/venv/bin/python

The script self-checks and prints the right interpreter path if it is wrong.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, os.path.expanduser("~/atlas-memory"))

LEDGER = Path(os.path.expanduser("~/atlas-memory/data/corrections.jsonl"))


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _fail(msg: str, code: int = 1) -> None:
    print(f"ATLAS_CORRECT: FAIL {msg}", file=sys.stderr)
    raise SystemExit(code)


def _load_store():
    try:
        import sqlite_vec  # noqa: F401
    except ModuleNotFoundError:
        venvs = sorted(Path(os.path.expanduser("~/.hermes/installs")).glob("*/environments/*/venv/bin/python"))
        hint = "\n  ".join(str(v) for v in venvs[:4]) or "(none found)"
        _fail(
            "sqlite_vec not importable by this interpreter "
            f"({sys.executable}).\nUse a PM generation venv, e.g.:\n  {hint}",
            2,
        )
    from atlas_memory.store import AtlasStore

    return AtlasStore().open()


def read_ledger() -> list[dict]:
    if not LEDGER.exists():
        return []
    rows = []
    for line in LEDGER.read_text().splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return rows


def append_ledger(entry: dict) -> None:
    LEDGER.parent.mkdir(parents=True, exist_ok=True)
    with LEDGER.open("a") as fh:
        fh.write(json.dumps(entry) + "\n")


def cmd_find(store, query: str, limit: int = 5) -> None:
    hits = store.search(query, limit=limit)
    if not hits:
        _fail(f"no atoms matched {query!r}")
    print(f"ATLAS_CORRECT: candidates for {query!r} (pass the id to --atom)")
    for h in hits:
        text = (h.get("text") or "").replace("\n", " ")
        print(
            f"  {h['id']}  imp={h.get('importance'):.2f}  veracity={h.get('veracity')}  "
            f"supersedes={h.get('supersedes') or '-'}  {text[:140]}"
        )


def cmd_correct(store, atom_id: str, text: str, reason: str, tags: list[str], kind: str) -> None:
    old = store.get_by_id(atom_id)
    if not old:
        _fail(f"atom {atom_id} not found")
    if old.get("supersedes") == atom_id:
        _fail(f"atom {atom_id} supersedes itself — refusing")

    old_tags = []
    try:
        old_tags = json.loads(old.get("tags") or "[]")
    except Exception:
        old_tags = []
    new_tags = sorted({*old_tags, *tags, "correction"})
    importance = max(float(old.get("importance") or 0.0), 0.7)

    new = store.put(
        text,
        kind=kind,
        veracity="stated",              # a human correction is stated truth
        confidence=0.95,
        source_ref=f"correction:{_now()}",
        importance=importance,
        tags=new_tags,
        supersedes=atom_id,
    )
    if not new or new.get("deduped"):
        _fail(f"correction did not create a new atom (got {new.get('id')!r} deduped)")

    entry = {
        "correction_id": "c_" + uuid.uuid4().hex[:8],
        "at": _now(),
        "old_id": atom_id,
        "old_text": old.get("text"),
        "old_veracity": old.get("veracity"),
        "old_source_ref": old.get("source_ref"),
        "new_id": new["id"],
        "new_text": text,
        "reason": reason,
        "patched": False,
        "patched_note": None,
    }
    append_ledger(entry)

    print(f"ATLAS_CORRECT: ok {entry['correction_id']}")
    print(f"  superseded {atom_id} -> {new['id']}")
    print(f"  old: {(old.get('text') or '')[:120]}")
    print(f"  new: {text[:120]}")
    print(f"  ledger: {LEDGER}")


def cmd_list(only_open: bool) -> None:
    rows = read_ledger()
    if only_open:
        rows = [r for r in rows if not r.get("patched")]
    if not rows:
        print("ATLAS_CORRECT: ledger empty" if not only_open else "ATLAS_CORRECT: no open corrections")
        return
    print(f"ATLAS_CORRECT: {len(rows)} correction(s){' open' if only_open else ''}")
    for r in reversed(rows):
        state = "PATCHED" if r.get("patched") else "OPEN"
        print(f"  [{state}] {r['correction_id']}  {r['at']}  {r['old_id']} -> {r['new_id']}")
        print(f"      why: {r.get('reason') or '-'}")
        print(f"      new: {(r.get('new_text') or '')[:130]}")


def cmd_patch(correction_id: str, note: str) -> None:
    rows = read_ledger()
    hit = None
    for r in rows:
        if r.get("correction_id") == correction_id:
            hit = r
            break
    if hit is None:
        _fail(f"correction {correction_id} not in ledger")
    hit["patched"] = True
    hit["patched_note"] = note
    hit["patched_at"] = _now()
    LEDGER.write_text("\n".join(json.dumps(r) for r in rows) + "\n")
    print(f"ATLAS_CORRECT: marked {correction_id} patched — {note}")


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="ATLAS correction loop (wrong answer -> superseding atom + ledger)")
    ap.add_argument("--atom", help="id of the atom that was wrong")
    ap.add_argument("--find", help="search for the wrong atom and list candidate ids")
    ap.add_argument("--text", help="the corrected fact (new atom text)")
    ap.add_argument("--reason", default="", help="how the wrong answer surfaced (who/what caught it)")
    ap.add_argument("--kind", default="fact", help="atom kind for the corrected fact (default fact)")
    ap.add_argument("--tags", default="", help="extra comma-separated tags")
    ap.add_argument("--list", action="store_true", help="print the correction ledger")
    ap.add_argument("--open", action="store_true", help="print only unpatched corrections")
    ap.add_argument("--mark-patched", metavar="CORRECTION_ID", help="mark a correction's source as patched")
    ap.add_argument("--note", default="", help="what document/skill was patched")
    args = ap.parse_args(argv)

    if args.list or args.open:
        cmd_list(only_open=args.open)
        return 0
    if args.mark_patched:
        cmd_patch(args.mark_patched, args.note)
        return 0

    store = _load_store()
    if args.find:
        cmd_find(store, args.find)
        return 0
    if not args.atom or not args.text:
        ap.error("--atom and --text are required (or use --find / --list)")
    cmd_correct(
        store,
        args.atom,
        args.text,
        args.reason,
        [t.strip() for t in args.tags.split(",") if t.strip()],
        args.kind,
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
