"""ATLAS Phase 8 — skill synthesizer + skill health scoring.

Design doc §10 (synth): end of a solved problem → capture "what worked" →
draft SKILL.md candidate → review queue → approve → lands in L4.
Design doc §4 L4 (health): per-skill health score from last-used mtime +
staleness + size. Existing ce-compound / instinct-learning formalized.

Synth uses the same guardrailed LLM client as extraction. Health is pure
filesystem stats — no LLM.
"""

from __future__ import annotations

import json
import os
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config

SKILLS_DIR = Path.home() / ".hermes" / "skills"


def score_skill(skill_md: Path) -> Dict[str, Any]:
    """Health score for one skill: freshness (mtime) + substance (size)."""
    st = skill_md.stat()
    age_days = (time.time() - st.st_mtime) / 86400.0
    size = st.st_size
    freshness = max(0.0, 1.0 - age_days / 180.0)  # 6-month decay
    substance = min(1.0, size / 3000.0)  # ~3KB = substantive
    score = round(0.6 * freshness + 0.4 * substance, 3)
    return {
        "name": skill_md.parent.name,
        "path": str(skill_md),
        "age_days": round(age_days, 1),
        "bytes": size,
        "health": score,
        "last_verified": datetime.fromtimestamp(st.st_mtime, tz=timezone.utc).date().isoformat(),
    }


def health_report(limit: int = 9999) -> Dict[str, Any]:
    """Health across all skills, sorted ascending (worst first)."""
    if not SKILLS_DIR.is_dir():
        return {"ok": False, "error": f"skills dir not found: {SKILLS_DIR}"}
    skills = [score_skill(p) for p in SKILLS_DIR.rglob("SKILL.md")]
    skills.sort(key=lambda s: s["health"])
    return {
        "ok": True,
        "count": len(skills),
        "mean_health": round(sum(s["health"] for s in skills) / max(1, len(skills)), 3),
        "worst": skills[: min(20, limit)],
        "best": skills[-5:][::-1],
    }


SYNTH_SYSTEM_PROMPT = """You write Hermes skill files (SKILL.md) from a worked solution.

Given a description of a task that was just solved, produce ONE complete
SKILL.md draft following this exact contract:
- YAML frontmatter with: name (lowercase-hyphen), description starting
  "Use when <trigger>." then one line of behavior (max ~57 chars for the
  trigger part)
- Numbered steps with concrete commands where relevant
- A "Pitfalls" section
- A "Verify" section (how to confirm it worked)
Do NOT invent capabilities or tools that weren't part of the solution.
Output ONLY the markdown file content, no commentary."""


def synthesize_skill(problem: str, solution: str, *, llm=None) -> Dict[str, Any]:
    """Draft a SKILL.md candidate from a solved problem.

    Returns {"ok", "draft", "suggested_name"}. Draft goes to the review
    queue by the caller — never written straight to ~/.hermes/skills/.
    """
    if llm is None:
        from .extraction import LLMClient

        llm = LLMClient()
    user_msg = f"PROBLEM SOLVED:\n{problem}\n\nWHAT WORKED (solution, steps, commands):\n{solution}"
    draft = llm.complete(
        [{"role": "system", "content": SYNTH_SYSTEM_PROMPT}, {"role": "user", "content": user_msg}],
        max_tokens=2000,
    )
    m = re.search(r"^name:\s*([a-z0-9-]+)", draft, re.MULTILINE)
    return {"ok": True, "draft": draft, "suggested_name": m.group(1) if m else "skill-candidate"}
