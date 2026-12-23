"""ATLAS Phase 7 — shared surface (fleet memory plane).

Design doc §9: surface.db holds fleet-wide facts accessible to all
specialist profiles + router. Private per-profile atoms stay private.
Sync lands later via the kanban/HTTP pattern; this module is the local
plane + the Source Registry importer.
"""

from __future__ import annotations

import re
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

from . import config

SURFACE_SCHEMA = """
CREATE TABLE IF NOT EXISTS surface_facts (
  id         INTEGER PRIMARY KEY AUTOINCREMENT,
  text       TEXT NOT NULL,
  kind       TEXT NOT NULL,         -- team_personal | infra | public_persona | source
  source     TEXT,                  -- e.g. 'source-registry', 'router', profile name
  created_at TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_surface_kind ON surface_facts(kind);
"""


def surface_path() -> Path:
    root = config.memory_dir()
    root.mkdir(parents=True, exist_ok=True)
    return root / "surface.db"


def open_surface() -> sqlite3.Connection:
    conn = sqlite3.connect(str(surface_path()))
    conn.row_factory = sqlite3.Row
    conn.executescript(SURFACE_SCHEMA)
    return conn


def surface_put(text: str, *, kind: str = "infra", source: str = "") -> Dict[str, Any]:
    conn = open_surface()
    try:
        cur = conn.execute(
            "INSERT INTO surface_facts (text, kind, source, created_at) VALUES (?,?,?,?)",
            (text, kind, source, datetime.now(timezone.utc).isoformat()),
        )
        conn.commit()
        return {"ok": True, "id": cur.lastrowid}
    finally:
        conn.close()


def surface_list(kind: str = "", limit: int = 50) -> List[Dict[str, Any]]:
    conn = open_surface()
    try:
        if kind:
            rows = conn.execute(
                "SELECT * FROM surface_facts WHERE kind=? ORDER BY id DESC LIMIT ?", (kind, limit)
            ).fetchall()
        else:
            rows = conn.execute("SELECT * FROM surface_facts ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        return [dict(r) for r in rows]
    finally:
        conn.close()


def import_source_registry(path: str) -> Dict[str, Any]:
    """Parse ~/Documents/Source-Registry.md → surface.db (kind='source').

    Tolerant parser: every markdown list item or table row becomes one fact;
    section headers become the source tag. Skips blank/heading lines.
    """
    p = Path(path).expanduser()
    if not p.exists():
        return {"ok": False, "error": f"registry not found: {p}"}
    lines = p.read_text(encoding="utf-8", errors="replace").splitlines()
    facts: List[str] = []
    current_section = "registry"
    for line in lines:
        s = line.strip()
        if not s:
            continue
        if s.startswith("#"):
            current_section = re.sub(r"[^a-zA-Z0-9 _-]", "", s.lstrip("#")).strip() or current_section
            continue
        item = re.sub(r"^[-*]\s+", "", s)
        item = re.sub(r"^\|(.+)\|$", r"\1", item).strip(" |")
        if len(item) < 8 or item.startswith("---"):
            continue
        facts.append(f"[{current_section}] {item}")
    conn = open_surface()
    inserted = 0
    try:
        for f in facts[:2000]:
            conn.execute(
                "INSERT INTO surface_facts (text, kind, source, created_at) VALUES (?,?,?,?)",
                (f, "source", "source-registry", datetime.now(timezone.utc).isoformat()),
            )
            inserted += 1
        conn.commit()
    finally:
        conn.close()
    return {"ok": True, "imported": inserted, "registry": str(p)}
