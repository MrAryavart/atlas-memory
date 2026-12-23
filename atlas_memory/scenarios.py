"""ATLAS L2 — scenarios: white-box episodic Markdown blocks.

Design doc §4 L2: each significant session/block becomes
  scenarios/YYYY/MM/YYYY-MM-DD-<slug>.md
with YAML frontmatter linking back to the L1 atoms it produced
(lossless traceability: Persona → Scenario → Atom → source_ref).

Scenarios are deterministic renders of atom groups + transcripts —
NO LLM involved, so they are cheap, testable, and can't fabricate.
"""

from __future__ import annotations

import os
import re
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import config


def _slug(text: str, limit: int = 48) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return (s[:limit].strip("-")) or "session"


def scenario_path(dt: datetime, slug: str) -> "os.PathLike":
    from pathlib import Path

    root = config.memory_dir() / "scenarios" / f"{dt.year:04d}" / f"{dt.month:02d}"
    root.mkdir(parents=True, exist_ok=True)
    return root / f"{dt.date().isoformat()}-{slug}.md"


def render_scenario(
    *,
    session_id: str,
    atoms: List[Dict[str, Any]],
    narrative: str,
    tags: Optional[List[str]] = None,
    importance: float = 0.6,
    dt: Optional[datetime] = None,
    slug_hint: str = "",
) -> str:
    """Render one L2 scenario file. Returns absolute path written.

    atoms: rows from the atoms table (dicts with id/text/kind/veracity).
    narrative: short human/agent-written summary of what happened.
    """
    dt = dt or datetime.now(timezone.utc)
    slug = _slug(slug_hint or narrative or session_id)
    path = scenario_path(dt, slug)

    atom_ids = [a["id"] for a in atoms]
    fm = [
        "---",
        f"date: {dt.date().isoformat()}",
        f"session: {session_id}",
        f"tags: [{', '.join(tags or [])}]",
        f"atoms: [{', '.join(atom_ids)}]",
        f"importance: {importance:.2f}",
        "---",
        "",
    ]
    body = [f"# {slug.replace('-', ' ').title()}", "", narrative.strip(), ""]
    if atoms:
        body.append("## Atoms")
        body.append("")
        for a in atoms:
            body.append(f"- `{a['id']}` ({a['kind']}/{a['veracity']}) {a['text']}")
        body.append("")

    text = "\n".join(fm + body)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return str(path)


def list_scenarios(limit: int = 50) -> List[str]:
    """Newest-first list of scenario file paths."""
    root = config.memory_dir() / "scenarios"
    if not root.exists():
        return []
    paths = sorted(root.rglob("*.md"), key=lambda p: p.stat().st_mtime, reverse=True)
    return [str(p) for p in paths[:limit]]
