"""ATLAS L3 — persona: curated identity card, white-box Markdown.

Design doc §4 L3: persona.md is the single source of truth for who the
user is. Built ONLY from atoms that are:
  - veracity stated|tool (NEVER inferred — anti-fabrication firewall)
  - kind identity|preference — plus high-importance goals/constraints
  - importance >= PERSONA_MIN_IMPORTANCE (default 0.65)

Deterministic builder: groups atoms into fixed sections, applies the
injection budget mechanically. Readable, auditable, no LLM — persona
accuracy is verifiable at a glance. LLM polish MAY be added later, only
as a rephrase pass over the same atom set (never adding facts).
"""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Dict, List

from . import config

# Section order + which kinds feed them
SECTIONS = [
    ("Identity", {"identity"}),
    ("Preferences", {"preference"}),
    ("Goals & Decisions", {"decision"}),
    ("Constraints & Truth Rules", {"lesson"}),
    ("Facts & Metrics", {"fact", "metric"}),
]

PERSONA_MIN_IMPORTANCE = 0.65


def select_persona_atoms(store, min_importance: float = PERSONA_MIN_IMPORTANCE) -> List[Dict[str, Any]]:
    """Atoms eligible for persona: stated/tool, kind-mapped, importance-gated."""
    rows = store.conn.execute(
        """
        SELECT id, text, kind, veracity, importance
        FROM atoms
        WHERE veracity IN ('stated', 'tool')
          AND importance >= ?
          AND (valid_until IS NULL OR valid_until > ?)
          AND merged_into IS NULL
          AND id NOT IN (SELECT supersedes FROM atoms WHERE supersedes IS NOT NULL)
        ORDER BY importance DESC, created_at DESC
        """,
        (min_importance, datetime.now(timezone.utc).isoformat()),
    ).fetchall()
    return [dict(r) for r in rows]


def render_persona(store, budget: int = config.PERSONA_BUDGET) -> str:
    """Build persona.md from eligible atoms. Returns absolute path written."""
    atoms = select_persona_atoms(store)
    path = config.memory_dir() / "persona.md"
    path.parent.mkdir(parents=True, exist_ok=True)

    lines = [
        "# Persona",
        "",
        f"_Generated {datetime.now(timezone.utc).date().isoformat()} from {len(atoms)} stated/tool atoms (importance ≥ {PERSONA_MIN_IMPORTANCE}). Never includes inferred content._",
        "",
    ]
    used = sum(len(l) + 1 for l in lines)

    for title, kinds in SECTIONS:
        section_atoms = [a for a in atoms if a["kind"] in kinds]
        if not section_atoms:
            continue
        header = f"## {title}"
        block = [header, ""]
        for a in section_atoms:
            line = f"- {a['text']} `[{a['id']}]`"
            if used + sum(len(b) + 1 for b in block) + len(line) > budget:
                break
            block.append(line)
        if len(block) > 2:
            lines.extend(block + [""])
            used += sum(len(b) + 1 for b in block) + 1

    text = "\n".join(lines)
    with open(path, "w", encoding="utf-8") as f:
        f.write(text)
    return str(path)


def persona_block(store, budget: int = config.PERSONA_BUDGET) -> str:
    """In-memory persona block for injection (no file write)."""
    atoms = select_persona_atoms(store)
    if not atoms:
        return ""
    lines: List[str] = ["## Persona"]
    used = len(lines[0]) + 1
    for a in atoms:
        line = f"- ({a['kind']}) {a['text']}"
        if used + len(line) + 1 > budget:
            break
        lines.append(line)
        used += len(line) + 1
    return "\n".join(lines) if len(lines) > 1 else ""
