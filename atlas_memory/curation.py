"""ATLAS curation — the passes that keep a store honest, as library functions.

These are the algorithms that used to live in `scripts/atlas-relink.py` and
`scripts/atlas-dedup-sweep.py`. They live here so the self-maintenance pass can
call them in-process: a one-click install must not depend on a user (or a cron
job) running a script from a checkout that may not exist any more.

Two rules hold everywhere in this module:

* **Nothing is ever deleted.** Duplicates get `merged_into`, conflicts get a
  review-queue item. The loser rows stay, with their provenance.
* **Semantic similarity is not factual equivalence.** A pair may only be folded
  when `claims_compatible()` agrees — a changed price, a negation or a temporal
  variant ("used to") is never a duplicate.
"""

from __future__ import annotations

import json
import re
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

VERACITY_RANK = {"stated": 4, "tool": 3, "imported": 2, "inferred": 1}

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

UNIT_LABEL = {
    "": "count", "%": "percent", "percent": "percent", "usd": "usd", "cad": "cad",
    "dollar": "dollar", "dollars": "dollar", "k": "k", "per month": "per month",
    "/mo": "per month", "/hr": "per hour", "/hour": "per hour", "per hour": "per hour",
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def numbers_in(text: str) -> Dict[str, set]:
    """Value tokens grouped by unit, so `$10` / `10 usd` / `10.0 usd` compare equal."""
    out: Dict[str, set] = {}
    for currency, raw, unit in NUM_RE.findall(text or ""):
        try:
            val = float(raw.replace(",", ""))
        except ValueError:
            continue
        unit = (unit or "").lower().strip()
        if not unit and currency:
            unit = "usd"
        if not unit:
            continue                      # a bare number is not a claim
        if float(val).is_integer():
            val = int(val)
        out.setdefault(unit, set()).add(val)
    return out


def value_conflict(na: Dict[str, set], nb: Dict[str, set]) -> List[str]:
    """Units where two texts state a *competing* value. Empty list = no conflict.

    A unit only counts when both texts state the same number of values in it:
    one text carrying an extra figure is extra detail, not a contradiction.
    """
    diffs: List[str] = []
    for unit in set(na) | set(nb):
        a, b = na.get(unit, set()), nb.get(unit, set())
        if not a or not b or len(a) != len(b):
            continue
        if a != b:
            diffs.append(f"{UNIT_LABEL.get(unit, unit)}: {sorted(a)} vs {sorted(b)}")
    return diffs


def _live_rows(store) -> Dict[str, Dict[str, Any]]:
    return {
        r["id"]: dict(r)
        for r in store.conn.execute(
            "SELECT rowid, id, text, kind, veracity, tags, importance, confidence, "
            "created_at, updated_at, supersedes, merged_into, pinned, source_ref, valid_until "
            "FROM atoms WHERE merged_into IS NULL"
        )
    }


# --------------------------------------------------------------------------- #
# relink
# --------------------------------------------------------------------------- #
def relink(
    store,
    *,
    days: int = 14,
    k: int = 5,
    related_min: float = 0.70,
    dup_min: float = 0.92,
    write: bool = True,
    max_atoms: int = 600,
) -> Dict[str, Any]:
    """Connect related atoms and flag value conflicts. Never deletes anything.

    Returns a report dict: edges written, conflict pairs, duplicate drift and
    atoms that look like they are fading (reported, not pruned).
    """
    import numpy as np

    ids, mat = store._vector_index()
    if len(ids) < 2:
        return {"atoms": len(ids), "skipped": "not enough embedded atoms", "edges": 0}

    rows = _live_rows(store)
    live_idx = [i for i, aid in enumerate(ids) if aid in rows]
    if len(live_idx) < 2:
        return {"atoms": len(live_idx), "skipped": "not enough live atoms", "edges": 0}
    live_ids = [ids[i] for i in live_idx]
    sub = mat[live_idx]
    if sub.shape[0] != len(live_ids):
        live_ids = live_ids[: sub.shape[0]]
    idx = {aid: i for i, aid in enumerate(live_ids)}

    cutoff = (datetime.now(timezone.utc) - timedelta(days=days)).isoformat(timespec="seconds")
    recent = [aid for aid in live_ids if rows[aid]["updated_at"] >= cutoff][:max_atoms]
    if not recent:
        recent = live_ids[:max_atoms]

    related: List[Tuple[str, str, float]] = []
    conflicts: List[Tuple[str, str, float, List[str]]] = []
    drift: List[Tuple[str, str, float]] = []
    seen: set = set()

    for aid in recent:
        i = idx[aid]
        sims = sub @ sub[i]
        order = np.argsort(-sims)
        kept = 0
        for j in order:
            jid = live_ids[int(j)]
            if jid == aid:
                continue
            sim = float(sims[int(j)])
            if sim < related_min or kept >= k:
                break
            pair = tuple(sorted((aid, jid)))
            if pair in seen:
                kept += 1
                continue
            seen.add(pair)
            kept += 1
            if sim >= dup_min:
                drift.append((aid, jid, sim))
                continue
            nconf = value_conflict(numbers_in(rows[aid]["text"]), numbers_in(rows[jid]["text"]))
            if nconf:
                conflicts.append((aid, jid, sim, nconf))
            related.append((aid, jid, sim))

    now = _now()
    written = 0
    if write:
        for a, b, sim in related:
            for src, dst in ((a, b), (b, a)):
                store.conn.execute(
                    "INSERT OR REPLACE INTO edges (from_id, to_id, relation, weight, created_at) "
                    "VALUES (?,?,?,?,?)",
                    (src, dst, "related_to", sim, now),
                )
            written += 1
        for a, b, sim, _ in conflicts:
            for src, dst in ((a, b), (b, a)):
                store.conn.execute(
                    "INSERT OR REPLACE INTO edges (from_id, to_id, relation, weight, created_at) "
                    "VALUES (?,?,?,?,?)",
                    (src, dst, "may_conflict", sim, now),
                )
        store.conn.commit()

    fading = [
        aid for aid, r in rows.items()
        if float(r["importance"] or 0) < FADING_IMPORTANCE
        and not int(r["pinned"] or 0)
        and (r["updated_at"] or "") < (datetime.now(timezone.utc) - timedelta(days=FADING_DAYS)).isoformat(timespec="seconds")
    ]

    return {
        "atoms": len(live_ids),
        "recent_window_days": days,
        "related_pairs": len(related),
        "edges_written": written,
        "conflict_pairs": len(conflicts),
        "duplicate_drift_pairs": len(drift),
        "conflicts": [
            {"a": a, "b": b, "similarity": round(sim, 3), "values": vals} for a, b, sim, vals in conflicts[:50]
        ],
        "fading_atoms": len(fading),
        "wrote": bool(write),
    }


# --------------------------------------------------------------------------- #
# conflicts → review queue
# --------------------------------------------------------------------------- #
def queue_conflicts(store, *, limit: int = 200) -> Dict[str, Any]:
    """Turn every `may_conflict` edge into ONE review item. Never auto-resolved."""
    existing = {
        r["source_ref"]
        for r in store.conn.execute("SELECT source_ref FROM review_queue WHERE status='pending'")
    }
    queued = 0
    for e in store.conn.execute(
        "SELECT from_id, to_id, weight FROM edges WHERE relation='may_conflict' LIMIT ?", (limit,)
    ):
        a = store.conn.execute("SELECT * FROM atoms WHERE id=?", (e["from_id"],)).fetchone()
        b = store.conn.execute("SELECT * FROM atoms WHERE id=?", (e["to_id"],)).fetchone()
        if a is None or b is None or a["merged_into"] or b["merged_into"]:
            continue
        key = f"consolidate:conflict:{e['from_id']}:{e['to_id']}"
        if key in existing:
            continue
        reasons = value_conflict(numbers_in(a["text"]), numbers_in(b["text"]))
        detail = f" ({'; '.join(reasons)})" if reasons else ""
        text = (
            f"CONFLICT{detail} sim {e['weight']:.2f}: "
            f"[{a['id']}] {a['text']}  VS  [{b['id']}] {b['text']}"
        )
        store.add_review(text=text[:1800], kind="fact", veracity="inferred",
                         confidence=0.5, source_ref=key)
        existing.add(key)
        queued += 1
    return {"conflicts_queued": queued, "pending_total": len(existing)}


# --------------------------------------------------------------------------- #
# dedup sweep
# --------------------------------------------------------------------------- #
class UnionFind:
    def __init__(self) -> None:
        self.p: Dict[str, str] = {}

    def find(self, x: str) -> str:
        self.p.setdefault(x, x)
        while self.p[x] != x:
            self.p[x] = self.p[self.p[x]]
            x = self.p[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.p[rb] = ra


def keeper_key(row: Dict[str, Any]) -> tuple:
    """pinned > veracity > importance > longer text > oldest > more tags."""
    tags = json.loads(row["tags"] or "[]")
    return (
        int(row["pinned"] or 0),
        VERACITY_RANK.get(row["veracity"], 0),
        float(row["importance"] or 0),
        len(row["text"] or ""),
        -int(row["rowid"]),
        len(tags),
    )


def dedup_sweep(
    store,
    *,
    threshold: Optional[float] = None,
    write: bool = True,
    archive_dir: Optional[Path] = None,
) -> Dict[str, Any]:
    """Fold near-duplicate atoms into one keeper. Losers get `merged_into`."""
    import numpy as np
    from . import config
    from .store import claims_compatible

    threshold = config.DEDUP_SIM_THRESHOLD if threshold is None else threshold
    ids, mat = store._vector_index()
    rows = {
        r["id"]: dict(r)
        for r in store.conn.execute(
            "SELECT rowid, id, text, kind, veracity, tags, importance, confidence, "
            "created_at, updated_at, pinned, source_ref FROM atoms "
            "WHERE supersedes IS NULL AND merged_into IS NULL"
        )
    }
    live_idx = [i for i, aid in enumerate(ids) if aid in rows]
    live_ids = [ids[i] for i in live_idx]
    sub = mat[live_idx] if live_idx else mat[:0]
    n = len(live_ids)

    uf = UnionFind()
    pairs = 0
    skipped_incompatible = 0
    if n:
        sims = sub @ sub.T
        np.fill_diagonal(sims, 0.0)
        ii, jj = np.where(np.triu(sims, 1) >= threshold)
        for a, b in zip(ii.tolist(), jj.tolist()):
            if not claims_compatible(rows[live_ids[a]]["text"], rows[live_ids[b]]["text"]):
                skipped_incompatible += 1
                continue
            uf.union(live_ids[a], live_ids[b])
            pairs += 1

    clusters: Dict[str, List[str]] = {}
    for aid in live_ids:
        clusters.setdefault(uf.find(aid), []).append(aid)
    clusters = {k: v for k, v in clusters.items() if len(v) > 1}

    plan: List[Tuple[str, List[str]]] = []
    for members in clusters.values():
        ms = sorted(members, key=lambda a: keeper_key(rows[a]), reverse=True)
        plan.append((ms[0], ms[1:]))

    report: Dict[str, Any] = {
        "threshold": threshold,
        "live_atoms": n,
        "pairs_at_or_above_threshold": pairs,
        "skipped_incompatible": skipped_incompatible,
        "clusters": len(plan),
        "folded": sum(len(v) for _, v in plan),
        "wrote": bool(write),
        "examples": [
            {"keeper": k, "losers": v[:5], "keeper_text": rows[k]["text"][:110]}
            for k, v in plan[:10]
        ],
    }
    if not write or not plan:
        return report

    if archive_dir is not None:
        try:
            archive_dir = Path(archive_dir)
            archive_dir.mkdir(parents=True, exist_ok=True)
            path = archive_dir / f"sweep-{time.strftime('%Y%m%d-%H%M%S')}.json"
            dump = {"threshold": threshold, "generated": _now(),
                    "clusters": [{"keeper": rows[k], "losers": [rows[l] for l in v]} for k, v in plan]}
            path.write_text(json.dumps(dump, indent=1, default=str))
            report["archive"] = str(path)
        except Exception as exc:                                  # never fail the pass on a report
            report["archive_error"] = f"{type(exc).__name__}: {exc}"

    now = _now()
    folded = 0
    try:
        store.conn.execute("BEGIN")
        for keeper, losers in plan:
            k = rows[keeper]
            imp = max([float(k["importance"])] + [float(rows[l]["importance"]) for l in losers])
            pinned = max([int(k["pinned"] or 0)] + [int(rows[l]["pinned"] or 0) for l in losers])
            updated = max([k["updated_at"]] + [rows[l]["updated_at"] for l in losers])
            tags: List[str] = []
            for a in [keeper] + losers:
                for t in json.loads(rows[a]["tags"] or "[]"):
                    if t not in tags:
                        tags.append(t)
            store.conn.execute(
                "UPDATE atoms SET importance=?, pinned=?, updated_at=?, tags=? WHERE id=?",
                (imp, pinned, updated, json.dumps(tags), keeper),
            )
            for l in losers:
                # provenance is never thrown away: the loser keeps its evidence
                store.conn.execute(
                    "UPDATE atoms SET merged_into=?, updated_at=? WHERE id=?", (keeper, now, l)
                )
                for s in store.conn.execute("SELECT source_ref FROM atom_sources WHERE atom_id=?", (l,)):
                    store.conn.execute(
                        "INSERT OR IGNORE INTO atom_sources (atom_id, source_ref, first_seen, last_seen) "
                        "VALUES (?,?,?,?)", (keeper, s["source_ref"], now, now),
                    )
                folded += 1
        store.conn.commit()
    except Exception:
        store.conn.rollback()
        raise
    report["folded"] = folded
    return report


# --------------------------------------------------------------------------- #
# the whole pass
# --------------------------------------------------------------------------- #
def curate(store, *, days: int = 14, dedup: bool = True, write: bool = True,
           archive_dir: Optional[Path] = None) -> Dict[str, Any]:
    """decay → relink → queue conflicts → dedup → analyse. The dream cycle."""
    out: Dict[str, Any] = {"started": _now()}
    try:
        out["decayed"] = store.decay_importance()
    except Exception as exc:
        out["decay_error"] = f"{type(exc).__name__}: {exc}"
    out["relink"] = relink(store, days=days, write=write)
    try:
        out["review"] = queue_conflicts(store)
    except Exception as exc:
        out["conflict_error"] = f"{type(exc).__name__}: {exc}"
    if dedup:
        try:
            out["dedup"] = dedup_sweep(store, write=write, archive_dir=archive_dir)
        except Exception as exc:
            out["dedup_error"] = f"{type(exc).__name__}: {exc}"
    try:
        store.conn.execute("ANALYZE")
        store.conn.commit()
    except Exception:
        pass
    out["finished"] = _now()
    return out
