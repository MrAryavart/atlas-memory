"""ATLAS Phase 6 — symbolic short-term memory (canvas + offload).

Design doc §6: for tool-heavy long tasks, keep a Mermaid-shaped symbolic
canvas (≤CANVAS_BUDGET chars) in context while bulky intermediate content
lives in refs/offload-*.md on disk. Drill back down by node_id.

No LLM. Deterministic. The canvas is just a graph of labeled nodes with
status, rendered as Mermaid; offload blobs are files the canvas references.
"""

from __future__ import annotations

import hashlib
import json
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import config

SCHEMA = """
CREATE TABLE IF NOT EXISTS canvas_nodes (
  node_id    TEXT PRIMARY KEY,
  label      TEXT NOT NULL,
  status     TEXT NOT NULL DEFAULT 'pending',  -- pending|active|done|blocked
  offload    TEXT,                              -- path to refs/offload file
  session_id TEXT,
  created_at TEXT NOT NULL,
  updated_at TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS canvas_links (
  from_id TEXT NOT NULL,
  to_id   TEXT NOT NULL,
  label   TEXT,
  PRIMARY KEY (from_id, to_id)
);
"""


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _ensure(store) -> None:
    store.conn.executescript(SCHEMA)
    store.conn.commit()


class Canvas:
    """Per-session symbolic task-state graph."""

    def __init__(self, store, session_id: str = ""):
        _ensure(store)
        self.store = store
        self.session_id = session_id

    def add_node(self, node_id: str, label: str, *, status: str = "pending") -> Dict[str, Any]:
        now = _now()
        self.store.conn.execute(
            "INSERT INTO canvas_nodes (node_id, label, status, session_id, created_at, updated_at)"
            " VALUES (?,?,?,?,?,?)"
            " ON CONFLICT(node_id) DO UPDATE SET label=excluded.label, updated_at=excluded.updated_at",
            (node_id, label, status, self.session_id, now, now),
        )
        self.store.conn.commit()
        return {"ok": True, "node_id": node_id}

    def set_status(self, node_id: str, status: str) -> Dict[str, Any]:
        self.store.conn.execute(
            "UPDATE canvas_nodes SET status=?, updated_at=? WHERE node_id=?",
            (status, _now(), node_id),
        )
        self.store.conn.commit()
        return {"ok": True, "node_id": node_id, "status": status}

    def link(self, from_id: str, to_id: str, label: str = "") -> Dict[str, Any]:
        self.store.conn.execute(
            "INSERT OR REPLACE INTO canvas_links (from_id, to_id, label) VALUES (?,?,?)",
            (from_id, to_id, label),
        )
        self.store.conn.commit()
        return {"ok": True}

    def offload(self, node_id: str, content: str) -> str:
        """Write bulky content to disk, attach the ref to the node. Returns path."""
        refs = config.memory_dir() / "refs"
        refs.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha1(content.encode())[:12].hex()
        path = refs / f"offload-{node_id}-{digest}.md"
        path.write_text(content)
        self.store.conn.execute(
            "UPDATE canvas_nodes SET offload=?, updated_at=? WHERE node_id=?",
            (str(path), _now(), node_id),
        )
        self.store.conn.commit()
        return str(path)

    def read(self, node_id: str) -> Optional[str]:
        row = self.store.conn.execute(
            "SELECT offload FROM canvas_nodes WHERE node_id=?", (node_id,)
        ).fetchone()
        if not row or not row["offload"]:
            return None
        try:
            with open(row["offload"], encoding="utf-8") as f:
                return f.read()
        except OSError:
            return None

    def clear(self) -> None:
        self.store.conn.execute("DELETE FROM canvas_nodes WHERE session_id=?", (self.session_id,))
        self.store.conn.execute(
            "DELETE FROM canvas_links WHERE from_id NOT IN (SELECT node_id FROM canvas_nodes)"
        )
        self.store.conn.commit()

    def render(self, budget: int = config.CANVAS_BUDGET) -> str:
        """Mermaid canvas, mechanically budget-capped."""
        nodes = self.store.conn.execute(
            "SELECT node_id, label, status, offload FROM canvas_nodes WHERE session_id=? ORDER BY created_at",
            (self.session_id,),
        ).fetchall()
        if not nodes:
            return ""
        links = self.store.conn.execute("SELECT * FROM canvas_links").fetchall()
        lines = ["```mermaid", "graph LR"]
        status_icon = {"done": "✅", "active": "🔨", "blocked": "⛔", "pending": "○"}
        for n in nodes:
            icon = status_icon.get(n["status"], "○")
            ref = "+" if n["offload"] else ""
            lines.append(f'  {n["node_id"]}["{icon} {n["label"]}{ref}"]')
        for l in links:
            lbl = f'|{l["label"]}|' if l["label"] else ""
            lines.append(f"  {l['from_id']} -->{lbl} {l['to_id']}")
        lines.append("```")
        text = "\n".join(lines)
        # Budget cap: drop links first, then oldest nodes
        while len(text) > budget and "☰" not in text:
            lines = lines[:-2] + ["  _[\"…truncated\"]"] + lines[-1:]
            lines = [l for i, l in enumerate(lines) if l not in lines[:i] or "-->" not in l]
            lines.append("```")
            text = "\n".join(dict.fromkeys(lines))
        return text[:budget]
