"""ATLAS Thoughts — memory that speaks up instead of waiting to be asked.

The field's measured gap (Hindsight "Thoughts", Dec 2026): recall-on-request
fails in long sessions because the prompt is the worst description of what the
agent will need. A thought is a memory pushed at the moment it becomes relevant.

Local pipeline: watch -> recall -> decide -> speak -> hear back.

  watch    caller passes the current turn text / recent tool context
  recall   one hybrid search (logged with source='thoughts')
  decide   gate on cosine similarity (relevance), cooldown (don't repeat),
           and the reader's own verdicts (already_knew >= 2 with 0 uses = stop)
  speak    a compact note carrying the atom id and its source_ref
  hear back  store.verdict('used|already_knew|all_clear|outdated', atom_id=...)

Decide is deterministic (no LLM call, no cost): cheap enough to run on every
turn. A model-backed judge can be layered on later behind the same interface.
"""

from __future__ import annotations

import json
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

# Tuning (same order of magnitude Hindsight reports for its gate)
SIM_FLOOR = 0.62          # below this the atom is not relevant enough to interrupt
TOP_K = 6                 # candidates examined per check
COOLDOWN_HOURS = 12       # don't repeat the same atom inside this window
SUPPRESS_ALREADY_KNEW = 2  # after N "already_knew" with no "used", stop surfacing


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _sims_for_hits(store, context: str, hits) -> Dict[str, float]:
    import numpy as np

    ids, mat = store._vector_index()
    if not len(ids):
        return {}
    pos = {aid: i for i, aid in enumerate(ids)}
    q = store._normalize(store._embed([context])[0])
    sims = mat @ q
    out = {}
    for h in hits:
        i = pos.get(h.get("id"))
        if i is not None:
            out[h["id"]] = float(sims[i])
    return out


def _suppressed(store, atom_id: str) -> bool:
    fb = store.conn.execute("SELECT * FROM atom_feedback WHERE atom_id=?", (atom_id,)).fetchone()
    if fb is None:
        return False
    if fb["used"] > 0:
        return False
    if fb["outdated"] > 0:
        return True
    return int(fb["already_knew"]) >= SUPPRESS_ALREADY_KNEW


def _in_cooldown(store, atom_id: str) -> bool:
    row = store.conn.execute(
        "SELECT ts FROM thought_log WHERE atom_id=? AND delivered=1 ORDER BY id DESC LIMIT 1",
        (atom_id,),
    ).fetchone()
    if row is None:
        return False
    try:
        ts = datetime.fromisoformat(row["ts"])
    except ValueError:
        return False
    if ts.tzinfo is None:
        ts = ts.replace(tzinfo=timezone.utc)
    return datetime.now(timezone.utc) - ts < timedelta(hours=COOLDOWN_HOURS)


def consider(store, context: str, *, sim_floor: float = SIM_FLOOR,
             top_k: int = TOP_K, log_miss: bool = False) -> Optional[Dict[str, Any]]:
    """Decide whether ONE atom should be surfaced for this context.

    Returns None when nothing clears the gate, otherwise:
      {speak, atom_id, sim, text, source_ref, note}
    """
    context = (context or "").strip()
    if not context:
        return None
    hits = store.search(context, limit=top_k, source="thoughts")
    if not hits:
        return None
    sims = _sims_for_hits(store, context, hits)
    best, best_sim = None, -1.0
    for h in hits:
        aid = h.get("id")
        s = sims.get(aid, -1.0)
        if s < sim_floor:
            continue
        if _suppressed(store, aid) or _in_cooldown(store, aid):
            continue
        if s > best_sim:
            best, best_sim = h, s
    if best is None:
        if log_miss:
            store.conn.execute(
                "INSERT INTO thought_log (ts, context, atom_id, sim, delivered, reason) "
                "VALUES (?,?,?,?,0,?)",
                (_now(), context[:500], None, round(max(sims.values(), default=0.0), 3), "below_gate"),
            )
            store.conn.commit()
        return None
    text = " ".join(str(best.get("text", "")).split())
    note = (
        f"ATLAS thought (relevant to this turn, sim {best_sim:.2f}): {text} "
        f"[{best['id']}] — source: {best.get('source_ref', '')}. "
        f"Judge it: if it changed what you will do, call atlas_verdict('used', atom_id='{best['id']}'); "
        f"if you already knew it, atlas_verdict('already_knew', ...)."
    )
    store.conn.execute(
        "INSERT INTO thought_log (ts, context, atom_id, sim, delivered, reason) "
        "VALUES (?,?,?,?,1,?)",
        (_now(), context[:500], best["id"], round(best_sim, 3), "delivered"),
    )
    store.conn.commit()
    return {
        "speak": True,
        "atom_id": best["id"],
        "sim": round(best_sim, 3),
        "text": text,
        "source_ref": best.get("source_ref", ""),
        "note": note,
    }


def funnel(store, days: int = 7) -> Dict[str, Any]:
    """Thought funnel: checks sent -> delivered -> verdict mix, in one dict."""
    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat()
    checks = store.conn.execute(
        "SELECT COUNT(*) c FROM recall_log WHERE source='thoughts' AND ts >= ?", (cutoff,)
    ).fetchone()["c"]
    delivered = store.conn.execute(
        "SELECT COUNT(*) c FROM thought_log WHERE delivered=1 AND ts >= ?", (cutoff,)
    ).fetchone()["c"]
    verdicts: Dict[str, int] = {}
    for r in store.conn.execute(
        "SELECT verdict, COUNT(*) c FROM recall_log WHERE source='thoughts' "
        "AND verdict IS NOT NULL AND ts >= ? GROUP BY verdict", (cutoff,)
    ):
        verdicts[r["verdict"]] = r["c"]
    top = [
        dict(r)
        for r in store.conn.execute(
            "SELECT atom_id, COUNT(*) c FROM thought_log WHERE delivered=1 AND ts >= ? "
            "GROUP BY atom_id ORDER BY c DESC LIMIT 10", (cutoff,)
        )
    ]
    used = verdicts.get("used", 0)
    judged = sum(verdicts.values())
    return {
        "days": days,
        "checks": checks,
        "delivered": delivered,
        "delivery_rate": round(delivered / checks, 3) if checks else 0.0,
        "verdicts": verdicts,
        "precision_used_per_judged": round(used / judged, 3) if judged else None,
        "top_atoms": top,
    }
