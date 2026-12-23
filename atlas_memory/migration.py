"""ATLAS Phase 9 — migration. One-way, additive, non-destructive.

Reads Mnemosyne's DB READ-ONLY (immutable URI) plus MEMORY.md/USER.md, and
imports into the ATLAS store:
  working_memory + episodic_memory → L1 atoms (veracity imported through,
  source_ref = mnemosyne:<table>:<id>)
  canonical_facts / memoria_preferences → L1 atoms (kind=identity/preference,
  stated, high importance — these feed persona)
  USER.md/MEMORY.md blocks → L1 atoms (stated, importance 0.85)

Mnemosyne is NEVER written. Import is idempotent via source_ref dedup.
"""

from __future__ import annotations

import json
import re
import sqlite3
from pathlib import Path
from typing import Any, Dict, List

MNEMO_DB = Path.home() / ".hermes" / "mnemosyne" / "data" / "mnemosyne.db"
MEMORY_MD = Path.home() / ".hermes" / "memories" / "MEMORY.md"
USER_MD = Path.home() / ".hermes" / "memories" / "USER.md"


def _already(store, source_ref: str) -> bool:
    row = store.conn.execute("SELECT 1 FROM atoms WHERE source_ref=? LIMIT 1", (source_ref,)).fetchone()
    return row is not None


def import_mnemosyne(store, db_path: str = str(MNEMO_DB)) -> Dict[str, Any]:
    if not Path(db_path).exists():
        return {"ok": False, "error": f"mnemosyne db not found: {db_path}"}
    src = sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True)
    src.row_factory = sqlite3.Row
    stats: Dict[str, int] = {}
    try:
        for table, default_kind in (("working_memory", "fact"), ("episodic_memory", "fact")):
            n = 0
            try:
                rows = src.execute(
                    f"SELECT id, content, source, importance, veracity FROM {table}"
                ).fetchall()
            except sqlite3.OperationalError:
                rows = src.execute(f"SELECT id, content, source, importance FROM {table}").fetchall()
                rows = [dict(r, veracity="imported") for r in rows]
            for r in rows:
                content = (r["content"] or "").strip()
                if len(content) < 12:
                    continue
                ref = f"mnemosyne:{table}:{r['id']}"
                if _already(store, ref):
                    continue
                veracity = (r["veracity"] or "imported").lower()
                if veracity not in {"stated", "tool", "inferred", "imported"}:
                    veracity = "imported"
                if veracity == "inferred":
                    # inferred imports go to review, never straight in
                    store.add_review(content, kind=default_kind, veracity="inferred",
                                     confidence=0.5, source_ref=ref)
                    continue
                store.put(content, kind=default_kind, veracity=veracity,
                          importance=min(1.0, max(0.1, float(r["importance"] or 0.5))),
                          source_ref=ref)
                n += 1
            stats[table] = n
        # canonical facts / preferences → high-importance identity/preference atoms
        for table, kind in (("canonical_facts", "identity"), ("memoria_preferences", "preference")):
            n = 0
            try:
                cols = [c[1] for c in src.execute(f"PRAGMA table_info({table})")]
                body_col = "body" if "body" in cols else ("content" if "content" in cols else cols[1])
                rows = src.execute(f"SELECT rowid AS _rid, * FROM {table}").fetchall()
                for r in rows:
                    rk = r.keys()
                    body = (r[body_col] or "").strip()
                    if len(body) < 8:
                        continue
                    ref = f"mnemosyne:{table}:{r['_rid']}"
                    if _already(store, ref):
                        continue
                    store.put(body, kind=kind, veracity="stated", importance=0.9, source_ref=ref)
                    n += 1
            except sqlite3.OperationalError:
                pass
            stats[table] = n
    finally:
        src.close()
    return {"ok": True, "imported": stats}


_BLOCK_RE = re.compile(r"^[A-Z][^\n]{8,}(?:\n(?!\s*§)[^\n]{8,})*", re.MULTILINE)


def import_memory_docs(store) -> Dict[str, Any]:
    """MEMORY.md / USER.md §-separated blocks → stated atoms (importance 0.85)."""
    stats: Dict[str, int] = {}
    for path in (USER_MD, MEMORY_MD):
        if not path.exists():
            continue
        target = "user" if "USER" in path.name else "memory"
        text = path.read_text(encoding="utf-8", errors="replace")
        blocks = [b.strip() for b in re.split(r"\n\s*§\s*\n", text) if len(b.strip()) >= 16]
        n = 0
        for i, block in enumerate(blocks):
            clean = re.sub(r"\s+", " ", block)[:600]
            ref = f"hermes:{target}.md:{i}"
            if _already(store, ref):
                continue
            store.put(clean, kind="preference" if target == "user" else "fact",
                      veracity="stated", importance=0.85, source_ref=ref)
            n += 1
        stats[path.name] = n
    return {"ok": True, "imported": stats}


def parity_report(store, db_path: str = str(MNEMO_DB)) -> Dict[str, Any]:
    """Traceability audit: how many ATLAS atoms resolve to a live Mnemosyne row."""
    src = sqlite3.connect(f"file:{db_path}?mode=ro&immutable=1", uri=True)
    src.row_factory = sqlite3.Row
    try:
        atoms = store.conn.execute(
            "SELECT id, source_ref FROM atoms WHERE source_ref LIKE 'mnemosyne:%'"
        ).fetchall()
        resolved = 0
        for a in atoms:
            try:
                _, table, rid = a["source_ref"].split(":", 2)
                col = "rowid" if table in ("canonical_facts", "memoria_preferences") else "id"
                hit = src.execute(f"SELECT 1 FROM {table} WHERE {col}=? LIMIT 1", (rid,)).fetchone()
                if hit:
                    resolved += 1
            except Exception:
                continue
        total_atoms = store.conn.execute("SELECT COUNT(*) AS c FROM atoms").fetchone()["c"]
        return {
            "ok": True,
            "atoms_total": total_atoms,
            "atoms_from_mnemosyne": len(atoms),
            "mnemosyne_refs_resolved": resolved,
            "traceability_pct": round(100.0 * resolved / max(1, len(atoms)), 2),
        }
    finally:
        src.close()
