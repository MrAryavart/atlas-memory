"""ATLAS Wiki — pages shared by agents and humans, rendered over atoms.

A page is a VIEW over the store, not a second database:

  - prose (summary, body) lives in wiki_pages, edited by humans or proposed by agents
  - facts are ordinary atoms tagged ``wiki:<slug>`` — they keep veracity, source_ref,
    supersede chains and decay exactly like every other atom
  - every write appends a wiki_revisions row (the diff history)
  - rendering writes a standalone markdown file to data/wiki/<slug>.md with the
    atom id next to every claim, so a reader can always check the source

Tiers: private (agent only) < fleet (agents across profiles) < public (humans).
Agent-proposed edits set ``propose=True``: the prose lands in review_queue as an
inferred candidate, and only an approved review writes it to the page.
"""

from __future__ import annotations

import json
import re
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List, Optional

from . import config

TIERS = {"private", "fleet", "public"}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def slugify(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")
    return s[:64] or "page"


def wiki_dir() -> Path:
    d = config.memory_dir() / "wiki"
    d.mkdir(parents=True, exist_ok=True)
    return d


def _tag(slug: str) -> str:
    return f"wiki:{slug}"


def _facts(store, slug: str) -> List[Dict[str, Any]]:
    """Live atoms tagged wiki:<slug>, newest first."""
    out = []
    for r in store.conn.execute(
        "SELECT * FROM atoms WHERE tags LIKE ? ORDER BY created_at DESC",
        (f'%"{_tag(slug)}"%',),
    ):
        if r["merged_into"]:
            continue
        out.append(dict(r))
    hidden = {
        x["supersedes"]
        for x in store.conn.execute("SELECT supersedes FROM atoms WHERE supersedes IS NOT NULL")
    }
    now = _now()
    live = []
    for a in out:
        if a["id"] in hidden:
            continue
        if a["valid_until"] and a["valid_until"] < now:
            continue
        live.append(a)
    return live


def get_page(store, slug: str) -> Optional[Dict[str, Any]]:
    row = store.conn.execute("SELECT * FROM wiki_pages WHERE slug=?", (slug,)).fetchone()
    if row is None:
        return None
    page = dict(row)
    page["owners"] = json.loads(page["owners"] or "[]")
    page["facts"] = _facts(store, slug)
    return page


def list_pages(store, tier: Optional[str] = None) -> List[Dict[str, Any]]:
    q = "SELECT slug, title, summary, tier, owners, updated_at FROM wiki_pages"
    args: tuple = ()
    if tier:
        q += " WHERE tier=?"
        args = (tier,)
    q += " ORDER BY slug"
    out = []
    for r in store.conn.execute(q, args):
        d = dict(r)
        d["owners"] = json.loads(d["owners"] or "[]")
        d["facts"] = len(_facts(store, d["slug"]))
        out.append(d)
    return out


def add_facts(store, slug: str, atom_ids: List[str], *, revise: bool = True) -> int:
    """Tag existing atoms as facts on a page. Returns number tagged."""
    n = 0
    for aid in atom_ids:
        row = store.conn.execute("SELECT id, tags FROM atoms WHERE id=?", (aid,)).fetchone()
        if row is None:
            continue
        tags = json.loads(row["tags"] or "[]")
        if _tag(slug) not in tags:
            tags.append(_tag(slug))
            store.conn.execute("UPDATE atoms SET tags=? WHERE id=?", (json.dumps(tags), aid))
            n += 1
    store.conn.commit()
    if n and revise:
        _revision(store, slug, note=f"+{n} facts")
    return n


def upsert_page(
    store,
    slug: str,
    *,
    title: Optional[str] = None,
    summary: Optional[str] = None,
    body: Optional[str] = None,
    tier: str = "public",
    owners: Optional[List[str]] = None,
    atom_ids: Optional[List[str]] = None,
    source_ref: str = "manual:wiki",
    note: str = "",
    propose: bool = False,
) -> Dict[str, Any]:
    """Create or edit a page. Agent edits pass propose=True (goes to review)."""
    slug = slugify(slug)
    if tier not in TIERS:
        raise ValueError(f"invalid tier {tier!r}; expected one of {sorted(TIERS)}")
    if propose:
        text = (summary or "") + "\n" + (body or "")
        rv = store.add_review(
            text=f"[wiki:{slug}] {text.strip()[:1500]}",
            kind="fact", veracity="inferred", confidence=0.6,
            source_ref=f"wiki-propose:{slug}:{source_ref}",
        )
        return {"ok": True, "proposed": True, "review_id": rv["id"], "slug": slug}

    now = _now()
    existing = store.conn.execute("SELECT * FROM wiki_pages WHERE slug=?", (slug,)).fetchone()
    if existing is None:
        store.conn.execute(
            "INSERT INTO wiki_pages (slug, title, summary, body, tier, owners, updated_at, created_at, source_ref) "
            "VALUES (?,?,?,?,?,?,?,?,?)",
            (slug, title or slug, summary or "", body or "", tier,
             json.dumps(owners or []), now, now, source_ref),
        )
    else:
        store.conn.execute(
            "UPDATE wiki_pages SET title=?, summary=?, body=?, tier=?, owners=?, updated_at=?, source_ref=? "
            "WHERE slug=?",
            (
                title if title is not None else existing["title"],
                summary if summary is not None else existing["summary"],
                body if body is not None else existing["body"],
                tier,
                json.dumps(owners) if owners is not None else existing["owners"],
                now, source_ref, slug,
            ),
        )
    store.conn.commit()
    if atom_ids:
        add_facts(store, slug, atom_ids, revise=False)
    _revision(store, slug, note=note or ("create" if existing is None else "edit"), source_ref=source_ref)
    return {"ok": True, "slug": slug, "page": get_page(store, slug)}


def _revision(store, slug: str, *, note: str = "", source_ref: str = "") -> None:
    row = store.conn.execute("SELECT * FROM wiki_pages WHERE slug=?", (slug,)).fetchone()
    if row is None:
        return
    ids = [a["id"] for a in _facts(store, slug)]
    store.conn.execute(
        "INSERT INTO wiki_revisions (slug, ts, title, summary, body, atom_ids, source_ref, note) "
        "VALUES (?,?,?,?,?,?,?,?)",
        (slug, _now(), row["title"], row["summary"], row["body"], json.dumps(ids), source_ref, note),
    )
    store.conn.commit()


def revisions(store, slug: str, limit: int = 20) -> List[Dict[str, Any]]:
    return [
        dict(r)
        for r in store.conn.execute(
            "SELECT id, slug, ts, title, summary, body, atom_ids, source_ref, note "
            "FROM wiki_revisions WHERE slug=? ORDER BY id DESC LIMIT ?",
            (slug, limit),
        )
    ]


def render_markdown(store, slug: str) -> str:
    page = get_page(store, slug)
    if page is None:
        return ""
    facts = page["facts"]
    lines = [
        "---",
        f"page: {page['slug']}",
        f"title: {page['title']}",
        f"tier: {page['tier']}",
        f"owners: {json.dumps(page['owners'])}",
        f"updated: {page['updated_at']}",
        f"sources: {json.dumps([a['id'] for a in facts])}",
        "---",
        "",
        f"# {page['title']}",
        "",
    ]
    if page["summary"]:
        lines += [page["summary"].strip(), ""]
    if page["body"]:
        lines += [page["body"].strip(), ""]
    lines += ["## Facts", ""]
    if not facts:
        lines += ["_(no atoms tagged to this page yet)_", ""]
    for a in facts:
        text = " ".join((a["text"] or "").split())
        lines.append(f"- {text} [{a['id']}] ({a['veracity']}, {a['created_at'][:10]})")
    lines += ["", "## Sources", ""]
    for a in facts:
        lines.append(f"- `{a['id']}` — {a['source_ref']}")
    return "\n".join(lines) + "\n"


def render_page(store, slug: str) -> Path:
    path = wiki_dir() / f"{slug}.md"
    path.write_text(render_markdown(store, slug))
    return path


def render_all(store) -> List[Path]:
    out = []
    for p in list_pages(store):
        out.append(render_page(store, p["slug"]))
    return out
