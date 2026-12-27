"""ATLAS self-maintenance — the part nobody has to think about.

A memory system that needs the owner to remember a cron job is not a memory
system, it is homework. ATLAS therefore maintains itself:

* the pass is **due on a jittered interval** (12 h ± 4 h, never a fixed clock),
* it runs **inside whichever process opens the store first after it is due**,
  on a daemon thread, so no user command, no scheduler and no service is needed,
* a **lease row** in the `meta` table makes it safe when five agents and a
  daemon open the same file at the same instant: exactly one of them runs it,
* a **failure never propagates** — it is recorded in `meta` and retried later,
* the pass writes its **own audit report** to `<memory>/../reports/`, so the
  "audits" a person used to have to run are just a file that exists.

The rules the pass keeps are the curation module's rules: nothing is deleted,
similar-but-contradictory claims are queued for a decision instead of merged.
"""

from __future__ import annotations

import json
import os
import random
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Optional

from . import config

K_LAST_RUN = "maintenance.last_run"
K_NEXT_DUE = "maintenance.next_due"
K_LEASE = "maintenance.lease"
K_RUNS = "maintenance.runs"
K_LAST_ERROR = "maintenance.last_error"
K_LAST_REPORT = "maintenance.last_report"

REPORT_KEEP = 30
_lock = threading.Lock()
_running = threading.Event()


# --------------------------------------------------------------------------- #
# meta helpers
# --------------------------------------------------------------------------- #
def _meta_get(store, key: str) -> Optional[str]:
    row = store.conn.execute("SELECT value FROM meta WHERE key=?", (key,)).fetchone()
    return row["value"] if row else None


def _meta_set(store, key: str, value: str) -> None:
    store.conn.execute(
        "INSERT INTO meta (key, value) VALUES (?,?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
        (key, value),
    )
    store.conn.commit()


def _epoch(iso: Optional[str]) -> float:
    if not iso:
        return 0.0
    try:
        return datetime.fromisoformat(iso.replace("Z", "+00:00")).timestamp()
    except Exception:
        return 0.0


# --------------------------------------------------------------------------- #
# schedule
# --------------------------------------------------------------------------- #
def next_interval_seconds(runs: int) -> float:
    """Jittered interval so the pass is never a fixed clock.

    The jitter is seeded from the run counter, not from time, so it is
    reproducible in tests while still looking human-irregular in production.
    """
    rnd = random.Random(1000 + runs)
    hours = config.MAINTENANCE_INTERVAL_HOURS + rnd.uniform(
        -config.MAINTENANCE_JITTER_HOURS, config.MAINTENANCE_JITTER_HOURS
    )
    return max(60.0, hours * 3600.0)


def due_in_seconds(store, now: Optional[float] = None) -> float:
    """Seconds until the pass is due. Negative = overdue."""
    now = time.time() if now is None else now
    raw = _meta_get(store, K_NEXT_DUE)
    if not raw:
        return 0.0                       # never run here: due immediately
    try:
        return float(raw) - now
    except ValueError:
        return 0.0


def status(store) -> Dict[str, Any]:
    runs = int(_meta_get(store, K_RUNS) or 0)
    last = _meta_get(store, K_LAST_RUN)
    return {
        "enabled": config.MAINTENANCE_ENABLED,
        "runs": runs,
        "last_run": last,
        "last_error": _meta_get(store, K_LAST_ERROR),
        "last_report": _meta_get(store, K_LAST_REPORT),
        "due_in_seconds": round(due_in_seconds(store), 1),
        "due_in_hours": round(due_in_seconds(store) / 3600.0, 2),
        "running_now": _running.is_set(),
        "lease": _meta_get(store, K_LEASE),
    }


# --------------------------------------------------------------------------- #
# lease
# --------------------------------------------------------------------------- #
def _acquire_lease(store, *, now: Optional[float] = None) -> bool:
    """One runner at a time, across processes. Returns True if we won."""
    now = time.time() if now is None else now
    lease = json.dumps({
        "pid": os.getpid(),
        "host": os.uname().nodename if hasattr(os, "uname") else "host",
        "expires_at": now + config.MAINTENANCE_LEASE_MINUTES * 60,
    })
    cur = store.conn.execute(
        "INSERT INTO meta (key, value) VALUES (?, ?) "
        "ON CONFLICT(key) DO UPDATE SET value=excluded.value "
        "WHERE CAST(json_extract(meta.value, '$.expires_at') AS REAL) < ? "
        "   OR CAST(json_extract(meta.value, '$.pid') AS INTEGER) = ?",
        (K_LEASE, lease, now, os.getpid()),
    )
    store.conn.commit()
    return bool(getattr(cur, "rowcount", 0))


def _release_lease(store) -> None:
    try:
        store.conn.execute("DELETE FROM meta WHERE key=?", (K_LEASE,))
        store.conn.commit()
    except Exception:
        pass


# --------------------------------------------------------------------------- #
# the pass
# --------------------------------------------------------------------------- #
def write_report(report: Dict[str, Any], store) -> Path:
    """Write the pass's own audit trail. Nobody has to read it; it just exists."""
    out_dir = Path(config.report_dir())
    out_dir.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    jpath = out_dir / f"maintenance-{stamp}.json"
    jpath.write_text(json.dumps(report, indent=1, default=str))

    rel = report.get("relink") or {}
    ded = report.get("dedup") or {}
    md = [
        f"# ATLAS maintenance — {report.get('finished', stamp)}",
        "",
        "Run automatically. Nothing here needs a decision; the conflicting claims "
        "(if any) are already in the review queue.",
        "",
        "| what | result |",
        "|---|---|",
        f"| atoms | {report.get('atoms_total', '?')} |",
        f"| importance decayed | {report.get('decayed', 0)} |",
        f"| related edges | {rel.get('related_pairs', 0)} |",
        f"| value conflicts flagged | {rel.get('conflict_pairs', 0)} |",
        f"| conflicts queued for review | {(report.get('review') or {}).get('conflicts_queued', 0)} |",
        f"| duplicate clusters folded | {ded.get('clusters', 0)} (atoms merged: {ded.get('folded', 0)}) |",
        f"| duplicates skipped as incompatible | {ded.get('skipped_incompatible', 0)} |",
        f"| atoms deleted | 0 |",
        "",
        f"Store: `{store.db_path}`",
    ]
    if report.get("review"):
        md.append(f"Pending review items: {report['review'].get('pending_total', 0)}")
    mpath = out_dir / f"maintenance-{stamp}.md"
    mpath.write_text("\n".join(md) + "\n")

    # keep the trail bounded
    olds = sorted(out_dir.glob("maintenance-*"))
    for p in olds[:-REPORT_KEEP]:
        try:
            p.unlink()
        except Exception:
            pass
    return mpath


def run(store, *, force: bool = False, dedup: Optional[bool] = None,
        days: Optional[int] = None) -> Dict[str, Any]:
    """Run one maintenance pass now. Idempotent and non-destructive."""
    from .curation import curate

    with _lock:
        if _running.is_set() and not force:
            return {"skipped": "already running in this process"}
        _running.set()
    try:
        if not config.MAINTENANCE_ENABLED and not force:
            return {"skipped": "maintenance disabled (ATLAS_MAINTENANCE=0)"}
        if not force and not _acquire_lease(store):
            return {"skipped": "another process holds the maintenance lease"}
        try:
            report = curate(
                store,
                days=config.RELINK_DAYS if days is None else days,
                dedup=config.MAINTENANCE_DEDUP if dedup is None else dedup,
                write=True,
                archive_dir=Path(config.report_dir()) / "dedup-archive",
            )
            try:
                report["atoms_total"] = store.stats().get("atoms")
            except Exception:
                pass
            path = write_report(report, store)
            runs = int(_meta_get(store, K_RUNS) or 0) + 1
            _meta_set(store, K_RUNS, str(runs))
            _meta_set(store, K_LAST_RUN, report.get("finished", ""))
            _meta_set(store, K_LAST_REPORT, str(path))
            _meta_set(store, K_NEXT_DUE, str(time.time() + next_interval_seconds(runs)))
            report["report_path"] = str(path)
            report["next_due_in_hours"] = round(next_interval_seconds(runs) / 3600.0, 2)
            return report
        except Exception as exc:                       # never break the caller
            _meta_set(store, K_LAST_ERROR, f"{type(exc).__name__}: {exc}")
            _meta_set(store, K_NEXT_DUE, str(time.time() + 900))
            return {"error": f"{type(exc).__name__}: {exc}", "retry_in_seconds": 900}
        finally:
            if not force:
                _release_lease(store)
    finally:
        _running.clear()


def ensure(store, *, blocking: bool = False, now: Optional[float] = None) -> Dict[str, Any]:
    """Cheap check called from `AtlasStore.open()`. Runs the pass if it is due.

    Never blocks the caller unless `blocking=True`, and never raises.
    """
    try:
        if not config.MAINTENANCE_ENABLED:
            return {"ran": False, "reason": "disabled"}
        if _running.is_set():
            return {"ran": False, "reason": "already running"}
        left = due_in_seconds(store, now=now)
        if left > 0:
            return {"ran": False, "reason": "not due", "due_in_seconds": round(left, 1)}
        if blocking:
            return {"ran": True, **run(store)}
        t = threading.Thread(target=run, args=(store,), name="atlas-maintenance", daemon=True)
        t.start()
        return {"ran": True, "thread": "atlas-maintenance", "due_in_seconds": round(left, 1)}
    except Exception as exc:                            # pragma: no cover - defensive
        return {"ran": False, "reason": f"{type(exc).__name__}: {exc}"}


def force_due(store) -> None:
    """Mark the pass due now (used by `atlas install` and by tests)."""
    _meta_set(store, K_NEXT_DUE, "0")
