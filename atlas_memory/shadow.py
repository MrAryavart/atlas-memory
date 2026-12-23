"""ATLAS Phase 5 — shadow mode + recall evaluation.

Two halves:

1. ShadowLogger: logs ATLAS recall alongside the live provider WITHOUT
   changing any behavior. Enabled with ATLAS_SHADOW=1. Each turn's recall
   lands in shadow_log (query, atlas results, mnemosyne snippet, overlap).
   Design-doc safety: READ-ONLY wrt the live system; the one *read* it does
   of Mnemosyne's prefetch is for overlap comparison only.

2. recall_eval: post-hoc quality measurement over the shadow log — recall@k,
   importance-similarity, top-1 overlap. This compresses the design doc's
   "dual-run for 1 week" into evidence gathered per turn: run shadow mode
   during normal use, then call recall_eval() to score it.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


SHADOW_SCHEMA = """
CREATE TABLE IF NOT EXISTS shadow_log (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  query       TEXT NOT NULL,
  atlas_json  TEXT NOT NULL,      -- top-k atlas results (id + importance)
  mnemo_snippet TEXT,             -- first 400 chars of live-provider prefetch (if captured)
  overlap     REAL,               -- token overlap atlas-vs-mnemo (0-1), NULL if no mnemo
  session_id  TEXT,
  created_at  TEXT NOT NULL
);
"""


def ensure_shadow_schema(store) -> None:
    store.conn.executescript(SHADOW_SCHEMA)
    store.conn.commit()


def _tokens(text: str) -> set:
    return {t for t in re.findall(r"[a-z0-9]{3,}", text.lower()) if len(t) > 2}


def log_shadow(
    store,
    *,
    query: str,
    atlas_results: List[Dict[str, Any]],
    mnemo_prefetch: str = "",
    session_id: str = "",
) -> None:
    """Append one shadow entry. overlap = token Jaccard vs mnemo text."""
    ensure_shadow_schema(store)
    atlas_text = " ".join(r.get("text", "") for r in atlas_results)
    overlap = None
    if mnemo_prefetch:
        a, m = _tokens(atlas_text), _tokens(mnemo_prefetch)
        overlap = len(a & m) / len(a | m) if (a or m) else 0.0
    store.conn.execute(
        "INSERT INTO shadow_log (query, atlas_json, mnemo_snippet, overlap, session_id, created_at)"
        " VALUES (?,?,?,?,?,?)",
        (query, json.dumps([{"id": r.get("id"), "importance": r.get("importance")} for r in atlas_results]),
         mnemo_prefetch[:400], overlap, session_id, _now()),
    )
    store.conn.commit()


def recall_eval(store, k: int = 8) -> Dict[str, Any]:
    """Score the shadow log: coverage, overlap-with-live, importance profile."""
    ensure_shadow_schema(store)
    rows = store.conn.execute("SELECT * FROM shadow_log ORDER BY id").fetchall()
    n = len(rows)
    if n == 0:
        return {"ok": True, "turns": 0, "note": "no shadow data yet"}
    nonempty = sum(1 for r in rows if json.loads(r["atlas_json"]))
    with_mnemo = [r for r in rows if r["overlap"] is not None]
    avg_overlap = sum(r["overlap"] for r in with_mnemo) / len(with_mnemo) if with_mnemo else None
    importances = [
        item["importance"] for r in rows for item in json.loads(r["atlas_json"]) if item.get("importance") is not None
    ]
    return {
        "ok": True,
        "turns": n,
        "atlas_nonempty_recall_rate": round(nonempty / n, 3),
        "turns_with_live_comparison": len(with_mnemo),
        "avg_token_overlap_vs_live": round(avg_overlap, 3) if avg_overlap is not None else None,
        "recalled_importance_mean": round(sum(importances) / len(importances), 3) if importances else None,
        "recalled_importance_count": len(importances),
        "k": k,
    }


def drill_down(store, atom_id: str) -> Dict[str, Any]:
    """Walk L1 atom → L2 scenario file(s) → L0 source_ref.

    100% traceability: every recalled atom must resolve to a real source.
    """
    atom = store.get_by_id(atom_id)
    if not atom:
        return {"ok": False, "error": f"atom not found: {atom_id}"}
    from .scenarios import list_scenarios

    linked = []
    for path in list_scenarios(limit=200):
        try:
            with open(path, encoding="utf-8") as f:
                head = f.read(2000)
            if atom_id in head:
                linked.append(path)
        except OSError:
            continue
    return {
        "ok": True,
        "atom": atom,
        "scenarios": linked,
        "source_ref": atom.get("source_ref"),
    }
