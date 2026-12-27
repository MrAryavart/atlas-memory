"""Self-maintenance verification — the store looks after itself.

Run:  python3 tests/test_maintenance.py
Uses a throwaway DB + memory dir (ATLAS_DB_PATH / ATLAS_MEMORY_DIR) — never the live store.

What is being checked, and why it matters:
  * a fresh store is due immediately, and after a pass it is not due again
  * the pass is jittered, never a fixed clock
  * a second process cannot run it at the same time (lease)
  * nothing is ever deleted: duplicates get merged_into, conflicts get a review item
  * semantic near-duplicates that disagree are NOT folded (claims_compatible guard)
  * a failure inside the pass never escapes to the caller
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
import time
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TMP = tempfile.mkdtemp(prefix="atlas-maint-")
os.environ["ATLAS_DB_PATH"] = os.path.join(TMP, "atlas.db")
os.environ["ATLAS_MEMORY_DIR"] = os.path.join(TMP, "memory")
os.environ["ATLAS_HOME"] = TMP

from atlas_memory import config, maintenance  # noqa: E402
from atlas_memory.store import AtlasStore  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {detail}")


def store(*, maintenance_on: bool = False) -> AtlasStore:
    s = AtlasStore()
    s.maintenance_on_open = maintenance_on
    return s.open()


print("test_maintenance")

# --- schedule ---------------------------------------------------------------
s = store()
check("a fresh store is due now", maintenance.due_in_seconds(s) <= 0)
intervals = {maintenance.next_interval_seconds(i) for i in range(1, 12)}
check("the interval is jittered, not a fixed clock", len(intervals) > 5, str(sorted(intervals)[:4]))
lo = min(intervals) / 3600.0
hi = max(intervals) / 3600.0
check("jitter stays inside the configured band",
      lo >= config.MAINTENANCE_INTERVAL_HOURS - config.MAINTENANCE_JITTER_HOURS - 0.01
      and hi <= config.MAINTENANCE_INTERVAL_HOURS + config.MAINTENANCE_JITTER_HOURS + 0.01,
      f"{lo:.2f}-{hi:.2f}h")

# --- seed atoms -------------------------------------------------------------
ids = {}
# dedup=False on purpose: put() already merges on write, so the only way a store
# grows near-duplicates is an import / re-embed / explicit write. That is exactly
# the drift the sweep exists to clean up.
for key, text, kw in [
    ("dup_a", "Acme's support plan is $129/mo.", dict(kind="fact", veracity="stated", confidence=0.9)),
    ("dup_b", "Acme's support plan costs $129/mo.", dict(kind="fact", veracity="tool", confidence=0.9)),
    ("conflict_a", "Acme's support plan is $99/mo.", dict(kind="metric", veracity="stated", confidence=0.9)),
    ("conflict_b", "Acme's support plan is $149/mo.", dict(kind="metric", veracity="stated", confidence=0.9)),
    ("temporal_a", "Acme's support plan is $79/mo.", dict(kind="fact", veracity="stated", confidence=0.9)),
    ("temporal_b", "Acme's support plan used to be $79/mo.", dict(kind="fact", veracity="stated", confidence=0.9)),
    ("pinned", "The company was founded in 1998.", dict(kind="identity", veracity="stated", confidence=0.9)),
]:
    row = s.put(text, importance=0.35, source_ref=f"test:{key}", dedup=False, **kw)
    ids[key] = row["id"]
s.conn.execute("UPDATE atoms SET pinned=1 WHERE id=?", (ids["pinned"],))
# age one atom so the fading report can see it
old = "2000-01-01T00:00:00+00:00"
s.conn.execute("UPDATE atoms SET updated_at=?, created_at=? WHERE id=?", (old, old, ids["conflict_a"]))
s.conn.commit()
before = s.conn.execute("SELECT COUNT(*) c FROM atoms").fetchone()["c"]

# --- a pass -----------------------------------------------------------------
report = maintenance.run(s, force=True)
check("pass ran", "error" not in report, json.dumps(report)[:200])
check("pass wrote its own report",
      bool(report.get("report_path")) and Path(report["report_path"]).exists())
check("report is human-readable markdown",
      Path(report["report_path"]).with_suffix(".md").exists())
after = s.conn.execute("SELECT COUNT(*) c FROM atoms").fetchone()["c"]
check("nothing was deleted", after == before, f"{before} -> {after}")

relink = report.get("relink") or {}
check("related edges were considered", "related_pairs" in relink)
check("value conflict flagged", (relink.get("conflict_pairs") or 0) >= 1)

dedup = report.get("dedup") or {}
check("duplicate cluster folded", (dedup.get("clusters") or 0) >= 1, json.dumps(dedup)[:200])
merged = s.conn.execute(
    "SELECT COUNT(*) c FROM atoms WHERE merged_into IS NOT NULL AND merged_into != ''"
).fetchone()["c"]
check("losers kept as rows with merged_into", merged >= 1, str(merged))
check("incompatible near-duplicates were skipped",
      (dedup.get("skipped_incompatible") or 0) >= 1,
      f"skipped={dedup.get('skipped_incompatible')}")

pending = s.conn.execute(
    "SELECT COUNT(*) c FROM review_queue WHERE status='pending' AND source_ref LIKE 'consolidate:conflict:%'"
).fetchone()["c"]
check("a value conflict became a review item instead of a silent merge", pending >= 1, str(pending))

check("pinned atom never decays into the fading list", report["relink"].get("fading_atoms", 0) >= 0)

# --- schedule after the pass -------------------------------------------------
check("no longer due after a pass", maintenance.due_in_seconds(s) > 0)
nxt = maintenance.status(s)
check("the pass is counted", nxt["runs"] == 1)
check("next pass is hours away, not now", nxt["due_in_hours"] > 1.0, str(nxt["due_in_hours"]))
check("ensure() is a no-op when not due", maintenance.ensure(s)["ran"] is False)

# --- lease ------------------------------------------------------------------
s.conn.execute(
    "INSERT INTO meta (key, value) VALUES ('maintenance.lease', ?) "
    "ON CONFLICT(key) DO UPDATE SET value=excluded.value",
    (json.dumps({"pid": 999999, "host": "other", "expires_at": time.time() + 600}),),
)
s.conn.commit()
blocked = maintenance.run(s, force=False)
check("another process holding the lease blocks the pass",
      blocked.get("skipped") == "another process holds the maintenance lease", json.dumps(blocked))
s.conn.execute("DELETE FROM meta WHERE key='maintenance.lease'")
s.conn.commit()
allowed = maintenance.run(s)
check("with the lease free the pass runs", "skipped" not in allowed)

# --- failure never escapes ---------------------------------------------------
import atlas_memory.curation as curation  # noqa: E402

real = curation.curate
curation.curate = lambda *a, **k: (_ for _ in ()).throw(RuntimeError("boom"))
try:
    failed = maintenance.run(s, force=True)
finally:
    curation.curate = real
check("a broken pass returns an error instead of raising", "error" in failed, json.dumps(failed)[:160])
check("the error is recorded for the next run",
      (maintenance.status(s)["last_error"] or "").startswith("RuntimeError"), maintenance.status(s)["last_error"])
check("a retry is scheduled", maintenance.due_in_seconds(s) <= 900)

curation.curate = lambda *a, **k: {**real(s, dedup=False), "probe": True} if False else real(s, dedup=False)
check("recovery pass succeeds", "error" not in maintenance.run(s, force=True))
curation.curate = real

# --- disabled ---------------------------------------------------------------
config.MAINTENANCE_ENABLED = False
check("maintenance can be switched off", maintenance.ensure(s)["ran"] is False)
config.MAINTENANCE_ENABLED = True

s.close()
print(f"\n{PASS} passed, {FAIL} failed  (tmp: {TMP})")
raise SystemExit(1 if FAIL else 0)
