#!/usr/bin/env python3
"""ATLAS re-link + drift pass — the "dream cycle" ATLAS was missing.

ATLAS decays importance, but nothing ever re-reads what it has stored: related
atoms stay unlinked, near-duplicates that slipped under the 0.92 dedup threshold
stay split, and facts whose numbers changed sit side by side with no conflict
signal. GBrain and Letta both close that with a nightly pass (re-link + flag
stale); this is the local, dependency-free version.

What it does
------------
1. **Re-link.** For every atom touched in the last --days, find its k nearest
   neighbours. Similarity in [--related-min, --dup-min) becomes a `related_to`
   edge (the `edges` table existed but nothing ever wrote it).
2. **Duplicate drift.** Similarity >= --dup-min but a different atom id means
   dedup should have merged them and didn't.
3. **Value conflict.** Two highly-similar atoms that state *different numbers*
   (prices, rates, counts, dates) are the exact "$10 vs $12" failure mode.
   Flagged as `may_conflict` edges with both values quoted.
4. **Fading atoms.** Old, low-importance, fully unlinked atoms — prunable, but
   only reported; nothing is ever deleted here.

Safety
------
* Dry-run by default. Edges are only written with --write-edges.
* Never deletes or mutates atoms, never writes the review queue.
* Reads through the store's own connection (WAL-safe), one commit at the end.

Usage
-----
    atlas-relink.py                         # dry run, last 7 days
    atlas-relink.py --days 30 --write-edges
    atlas-relink.py --days 7 --also-report ~/atlas-memory/data/relink/$(date +%F).json

Interpreter must have sqlite_vec (see atlas-correct.py).
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, os.path.expanduser("~/atlas-memory"))

REPORT_DIR = Path(os.path.expanduser("~/atlas-memory/data/relink"))
FADING_DAYS = 180
FADING_IMPORTANCE = 0.40

# Optional currency prefix + number + optional trailing unit. Only values that
# carry a unit (currency, %, /mo, /hr) are ever treated as claims: bare numbers
# are codes, ports, dates and measurements, and comparing them produces noise.
NUM_RE = re.compile(
    r"(?<![\w.])((?:ca?)?\$)?\s?(\d{1,3}(?:,\d{3})+|\d+(?:\.\d+)?)\s*"
    r"(%|percent|usd|cad|dollars?|per\s+month|\/mo|\/hr|\/hour|per\s+hour|k\b)?",
    re.IGNORECASE,
)


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def _fail(msg: str, code: int = 1) -> None:
    print(f"ATLAS_RELINK: FAIL {msg}", file=sys.stderr)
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


def numbers_in(text: str) -> dict[str, set]:
    """Value tokens grouped by unit, so $10 / 10 usd / 10.0 usd compare equal.

    Precision-first: only values carrying a unit (currency prefix, %, /mo,
    /hr) are kept. Bare numbers are codes, ports, dates and measurements —
    comparing them produced nothing but false conflicts.
    """
    out: dict[str, set] = {}
    for currency, raw, unit in NUM_RE.findall(text or ""):
        try:
            val = float(raw.replace(",", ""))
        except ValueError:
            continue
        unit = (unit or "").lower().strip()
        if not unit and currency:
            unit = "usd"
        if not unit:
            continue              # a bare number is not a claim
        if float(val).is_integer():
            val = int(val)
        out.setdefault(unit, set()).add(val)
    return out


UNIT_LABEL = {"": "count", "%": "percent", "percent": "percent", "usd": "usd", "cad": "cad",
              "dollar": "dollar", "dollars": "dollar", "k": "k", "per month": "per month",
              "/mo": "per month", "/hr": "per hour", "/hour": "per hour", "per hour": "per hour"}


def value_conflict(na: dict[str, set], nb: dict[str, set]) -> list[str]:
    """Units where two texts state a *competing* value. Empty list = no conflict.

    A unit only counts when both texts state the same number of values in it:
    one text carrying an extra figure is extra detail, not a contradiction.
    """
    diffs = []
    for unit in set(na) | set(nb):
        a, b = na.get(unit, set()), nb.get(unit, set())
        if not a or not b or len(a) != len(b):
            continue
        if a != b:
            label = UNIT_LABEL.get(unit, unit)
            diffs.append(f"{label}: {sorted(a)} vs {sorted(b)}")
    return diffs


def main(argv: list[str]) -> int:
    ap = argparse.ArgumentParser(description="ATLAS re-link / drift pass")
    ap.add_argument("--days", type=int, default=7, help="window of recently touched atoms (default 7)")
    ap.add_argument("--k", type=int, default=5, help="neighbours kept per atom (default 5)")
    ap.add_argument("--related-min", type=float, default=0.70, help="min cosine for a related_to edge")
    ap.add_argument("--dup-min", type=float, default=0.92, help="cosine at/above which atoms count as duplicate drift")
    ap.add_argument("--write-edges", action="store_true", help="actually insert edges (default dry run)")
    ap.add_argument("--max", type=int, default=600, help="cap on atoms examined (newest first)")
    ap.add_argument("--also-report", help="path for a JSON report")
    args = ap.parse_args(argv)

    import numpy as np

    store = _load_store()
    conn = store.conn
    cutoff = (datetime.now(timezone.utc) - timedelta(days=args.days)).isoformat(timespec="seconds")

    rows = [
        dict(r)
        for r in conn.execute(
            "SELECT id, text, tags, importance, created_at, updated_at, supersedes, pinned, merged_into "
            "FROM atoms WHERE merged_into IS NULL ORDER BY updated_at DESC"
        )
    ]
    if not rows:
        print("ATLAS_RELINK: store empty")
        return 0

    emb_rows = {
        r["atom_id"]: r["embedding"]
        for r in conn.execute("SELECT atom_id, embedding FROM atom_embeddings")
    }
    ids, vecs = [], []
    for r in rows:
        raw = emb_rows.get(r["id"])
        if not raw:
            continue
        try:
            v = json.loads(raw)
        except Exception:
            continue
        ids.append(r["id"])
        vecs.append(v)
    if len(ids) < 2:
        print("ATLAS_RELINK: not enough embedded atoms")
        return 0

    mat = np.asarray(vecs, dtype=np.float32)
    norms = np.linalg.norm(mat, axis=1, keepdims=True)
    norms[norms == 0] = 1.0
    mat = mat / norms
    idx = {a: i for i, a in enumerate(ids)}
    by_id = {r["id"]: r for r in rows}

    recent = [r["id"] for r in rows if r["id"] in idx and r["updated_at"] >= cutoff][: args.max]
    if not recent:
        print(f"ATLAS_RELINK: nothing touched in the last {args.days}d")
        return 0

    related, dups, conflicts = [], [], []
    for a in recent:
        i = idx[a]
        sims = mat @ mat[i]
        order = np.argsort(-sims)
        kept = 0
        for j in order:
            if j == i:
                continue
            b = ids[int(j)]
            sim = float(sims[int(j)])
            if sim < args.related_min:
                break
            src, dst = by_id[a], by_id[b]
            if src.get("supersedes") == b or dst.get("supersedes") == a:
                continue  # existing version chain, not a discovery
            pair = (a, b)
            if sim >= args.dup_min:
                na, nb = numbers_in(src.get("text", "")), numbers_in(dst.get("text", ""))
                diffs = value_conflict(na, nb)
                if diffs:
                    conflicts.append(
                        {
                            "a": a, "b": b, "sim": round(sim, 4),
                            "diffs": diffs,
                            "text_a": (src.get("text") or "")[:200],
                            "text_b": (dst.get("text") or "")[:200],
                        }
                    )
                else:
                    dups.append({"a": a, "b": b, "sim": round(sim, 4)})
                continue
            if kept < args.k:
                related.append({"a": a, "b": b, "sim": round(sim, 4)})
                kept += 1

    linked = {e["a"] for e in related} | {e["b"] for e in related}
    old_cut = (datetime.now(timezone.utc) - timedelta(days=FADING_DAYS)).isoformat(timespec="seconds")
    fading = [
        {"id": r["id"], "importance": r["importance"], "updated_at": r["updated_at"],
         "text": (r["text"] or "")[:160]}
        for r in rows
        if r["updated_at"] < old_cut
        and float(r["importance"] or 0) < FADING_IMPORTANCE
        and r["id"] not in linked
        and not r["pinned"]
    ][:40]

    written = 0
    if args.write_edges and (related or conflicts):
        now = _now()
        with conn:  # single transaction
            for e in related:
                conn.execute(
                    "INSERT OR REPLACE INTO edges (from_id, to_id, relation, weight, created_at) "
                    "VALUES (?,?,?,?,?)",
                    (e["a"], e["b"], "related_to", e["sim"], now),
                )
                written += 1
            for e in conflicts:
                conn.execute(
                    "INSERT OR REPLACE INTO edges (from_id, to_id, relation, weight, created_at) "
                    "VALUES (?,?,?,?,?)",
                    (e["a"], e["b"], "may_conflict", e["sim"], now),
                )
                written += 1

    print(f"ATLAS_RELINK: window={args.days}d examined={len(recent)} atoms_pool={len(ids)}")
    print(f"  related_to candidates : {len(related)}")
    print(f"  duplicate drift       : {len(dups)}")
    print(f"  value conflicts       : {len(conflicts)}")
    print(f"  fading / unlinked     : {len(fading)}")
    print(f"  edges written         : {written}" + ("" if args.write_edges else "  (dry run — pass --write-edges)"))

    for e in conflicts[:8]:
        print(f"  CONFLICT {e['sim']}  {e['a']} ~ {e['b']}  [{'; '.join(e['diffs'])}]")
        print(f"           A: {e['text_a'][:110]}")
        print(f"           B: {e['text_b'][:110]}")
    for e in dups[:5]:
        print(f"  DUP {e['sim']}  {e['a']} ~ {e['b']}")
    for e in related[:5]:
        print(f"  LINK {e['sim']}  {e['a']} ~ {e['b']}")

    report = {
        "ran_at": _now(),
        "days": args.days,
        "examined": len(recent),
        "pool": len(ids),
        "dry_run": not args.write_edges,
        "counts": {
            "related": len(related), "duplicates": len(dups),
            "conflicts": len(conflicts), "fading": len(fading), "edges_written": written,
        },
        "related": related,
        "duplicates": dups,
        "conflicts": conflicts,
        "fading": fading,
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    auto = REPORT_DIR / f"{datetime.now(timezone.utc):%Y-%m-%dT%H%M%S}.json"
    auto.write_text(json.dumps(report, indent=2))
    if args.also_report:
        Path(os.path.expanduser(args.also_report)).write_text(json.dumps(report, indent=2))
    print(f"  report: {auto}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
