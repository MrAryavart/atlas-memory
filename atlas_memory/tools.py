"""ATLAS tool schemas + handlers (Phase 2: put/get).

These mirror the design doc's L1 atom operations. Phase 5 adds
memory_drill_down; Phase 6 adds the canvas/offload tools.
"""

from __future__ import annotations

import json
from typing import Any, Dict, List

from . import config


def tool_schemas() -> List[Dict[str, Any]]:
    return [
        {
            "name": "atlas_put",
            "description": (
                "Store one atomic memory (atom) in ATLAS with veracity tagging. "
                "veracity: 'stated' = user explicitly said it, 'tool' = observed from "
                "tool/system output, 'inferred' = agent reasoning (goes through "
                "review before promotion), 'imported' = migrated from another system. "
                "Never present inferred facts as stated. "
                "supersedes=<atom_id> marks this atom as the NEWER version of that atom "
                "(the old atom is hidden from recall; pass include_superseded=True on "
                "atlas_get to see full history). pinned=True marks permanent facts "
                "that must never decay (stable identity facts, e.g. 'sun is part of "
                "solar system')."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "text": {"type": "string", "description": "One atomic fact."},
                    "kind": {
                        "type": "string",
                        "enum": ["preference", "fact", "identity", "decision", "metric", "lesson", "entity", "task", "event"],
                        "default": "fact",
                    },
                    "veracity": {
                        "type": "string",
                        "enum": ["stated", "tool", "inferred", "imported"],
                        "default": "stated",
                    },
                    "confidence": {"type": "number", "default": 0.7, "minimum": 0, "maximum": 1},
                    "source_ref": {"type": "string", "default": "manual:test"},
                    "importance": {"type": "number", "default": 0.5, "minimum": 0, "maximum": 1},
                    "tags": {"type": "array", "items": {"type": "string"}, "default": []},
                    "valid_until": {"type": "string", "default": "", "description": "ISO date; empty = never expires"},
                    "supersedes": {"type": "string", "default": "", "description": "atom_id of the older version this atom replaces"},
                    "pinned": {"type": "boolean", "default": False, "description": "permanent fact; immune to importance decay"},
                },
                "required": ["text"],
            },
        },
        {
            "name": "atlas_get",
            "description": (
                "Recall relevant atoms from ATLAS for a query (hybrid BM25+vector, "
                "RRF-fused, importance-boosted). Returns atoms with id, text, kind, "
                "veracity, importance, source_ref so answers stay traceable. "
                "Superseded (old-version) atoms are excluded unless include_superseded=True."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "query": {"type": "string"},
                    "limit": {"type": "integer", "default": config.RECALL_TOP_K, "minimum": 1, "maximum": 20},
                    "include_superseded": {"type": "boolean", "default": False, "description": "include old-version atoms in results"},
                    "as_of": {"type": "string", "default": "", "description": "ISO date/time — answer as memory stood then (the value current at that date, not the latest)"},
                    "explain": {"type": "boolean", "default": False, "description": "attach the ranking breakdown per atom (fts_rank, vec_rank, vec_sim, rrf, importance, confidence, score)"},
                },
                "required": ["query"],
            },
        },
        {
            "name": "atlas_history",
            "description": (
                "Version chain of an atom, newest first — every earlier value it replaced "
                "(for example the price before the current one). Pass any version's id."
            ),
            "parameters": {
                "type": "object",
                "properties": {"atom_id": {"type": "string"}},
                "required": ["atom_id"],
            },
        },
        {
            "name": "atlas_stats",
            "description": "ATLAS store statistics: atom counts by kind and veracity.",
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "name": "atlas_capture",
            "description": (
                "Explicitly run L1 extraction on the current capture buffer "
                "(veracity-tagged atoms; inferred/low-confidence land in review)."
            ),
            "parameters": {"type": "object", "properties": {}},
        },
        {
            "name": "atlas_review_queue",
            "description": (
                "List items awaiting human review (inferred or low-confidence "
                "extractions). Nothing auto-promotes — a human or the agent "
                "must approve before they become atoms."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "status": {"type": "string", "enum": ["pending", "approved", "rejected"], "default": "pending"},
                    "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 100},
                },
            },
        },
        {
            "name": "atlas_review_decision",
            "description": "Approve (promote to atom) or reject a review-queue item.",
            "parameters": {
                "type": "object",
                "properties": {
                    "review_id": {"type": "string"},
                    "approve": {"type": "boolean", "description": "true = promote to atom, false = reject"},
                },
                "required": ["review_id", "approve"],
            },
        },
        {
            "name": "atlas_persona",
            "description": (
                "L3 persona (white-box Markdown). action='read' returns persona.md content; "
                "'rebuild' regenerates it from high-importance stated/tool atoms "
                "(never inferred). Persona is the single source of truth for who the user is."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["read", "rebuild"], "default": "read"},
                },
            },
        },
        {
            "name": "atlas_scenarios",
            "description": (
                "List L2 scenario files (white-box episodic memory, newest first), "
                "or read one by path. Scenarios link back to the atoms they produced."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string", "default": "", "description": "Read this scenario file; empty = list"},
                    "limit": {"type": "integer", "default": 20, "minimum": 1, "maximum": 100},
                },
            },
        },
        {
            "name": "atlas_verdict",
            "description": (
                "Tell ATLAS what a recall was worth: 'used' (it changed what you did), "
                "'already_knew' (correct, you knew it), 'all_clear' (correct but nothing "
                "to change), 'outdated' (wrong now — ATLAS will flag it for correction). "
                "Pass the atom id you are judging. This is stored with the recall and "
                "trains which memories are worth surfacing."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "verdict": {"type": "string", "enum": ["used", "already_knew", "all_clear", "outdated"]},
                    "atom_id": {"type": "string", "default": ""},
                    "recall_id": {"type": "integer", "default": 0},
                },
                "required": ["verdict"],
            },
        },
        {
            "name": "atlas_report",
            "description": "Recall telemetry for the last N days: volume, latency, verdict mix, most useful atoms.",
            "parameters": {
                "type": "object",
                "properties": {
                    "days": {"type": "integer", "default": 7, "minimum": 1, "maximum": 365},
                },
            },
        },
        {
            "name": "atlas_thoughts",
            "description": (
                "Proactive recall: ask ATLAS whether one memory should be surfaced for the current "
                "context. Returns {thought: null} most of the time (below the relevance gate or "
                "cooldown), or a single note with the atom id and source. action='funnel' returns "
                "the thought funnel: checks -> delivered -> verdicts."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["consider", "funnel"], "default": "consider"},
                    "context": {"type": "string", "default": "", "description": "Current turn text / tool context"},
                    "days": {"type": "integer", "default": 7, "minimum": 1, "maximum": 365},
                    "log_miss": {"type": "boolean", "default": False},
                },
            },
        },
        {
            "name": "atlas_wiki",
            "description": (
                "ATLAS Wiki — pages shared by agents and humans, rendered from the same atoms. "
                "action='list' lists pages; 'show' returns a page with its facts; 'upsert' creates or "
                "edits a page (agents pass propose=true: the prose goes to the review queue and only "
                "an approved review changes the page); 'add_facts' tags atom ids onto a page; "
                "action='render' writes the markdown file and returns it."
            ),
            "parameters": {
                "type": "object",
                "properties": {
                    "action": {"type": "string", "enum": ["list", "show", "upsert", "add_facts", "render"],
                               "default": "list"},
                    "slug": {"type": "string", "default": ""},
                    "title": {"type": "string", "default": ""},
                    "summary": {"type": "string", "default": ""},
                    "body": {"type": "string", "default": ""},
                    "tier": {"type": "string", "enum": ["private", "fleet", "public"], "default": "public"},
                    "atom_ids": {"type": "array", "items": {"type": "string"}, "default": []},
                    "propose": {"type": "boolean", "default": False},
                },
            },
        },
    ]


def handle_tool_call(store, tool_name: str, args: Dict[str, Any]) -> str:
    if tool_name == "atlas_put":
        atom = store.put(
            text=args.get("text", ""),
            kind=args.get("kind", "fact"),
            veracity=args.get("veracity", "stated"),
            confidence=float(args.get("confidence", config.DEFAULT_CONFIDENCE)),
            source_ref=args.get("source_ref", "manual:test"),
            importance=float(args.get("importance", config.DEFAULT_IMPORTANCE)),
            tags=args.get("tags") or [],
            valid_until=args.get("valid_until") or None,
            supersedes=args.get("supersedes") or None,
            pinned=bool(args.get("pinned", False)),
        )
        return json.dumps({"ok": True, "atom": {k: atom.get(k) for k in ("id", "text", "kind", "veracity", "source_ref", "importance", "pinned", "supersedes", "deduped")}}, default=str)
    if tool_name == "atlas_get":
        results = store.search(
            query=args.get("query", ""),
            limit=int(args.get("limit", config.RECALL_TOP_K)),
            include_superseded=bool(args.get("include_superseded", False)),
            source="tool",
            explain=bool(args.get("explain", False)),
            as_of=(args.get("as_of") or None),
        )
        return json.dumps({"ok": True, "results": results}, default=str)
    if tool_name == "atlas_history":
        return json.dumps({"ok": True, "versions": store.history(args.get("atom_id", ""))}, default=str)
    if tool_name == "atlas_stats":
        return json.dumps({"ok": True, "stats": store.stats()}, default=str)
    if tool_name == "atlas_capture":
        # Requires the provider's pipeline — dispatch happens in provider.handle_tool_call
        raise NotImplementedError("atlas_capture handled by provider")
    if tool_name == "atlas_review_queue":
        items = store.list_review(status=args.get("status", "pending"), limit=int(args.get("limit", 20)))
        return json.dumps({"ok": True, "items": items}, default=str)
    if tool_name == "atlas_review_decision":
        result = store.review_decision(args.get("review_id", ""), bool(args.get("approve", False)))
        return json.dumps(result, default=str)
    if tool_name == "atlas_persona":
        from .persona import render_persona

        path = config.memory_dir() / "persona.md"
        action = args.get("action", "read")
        if action == "rebuild" or not path.exists():
            render_persona(store)
        if not path.exists():
            return json.dumps({"ok": True, "content": "", "note": "no eligible atoms yet (need stated/tool, importance >= 0.65)"})
        return json.dumps({"ok": True, "path": str(path), "content": path.read_text()})
    if tool_name == "atlas_verdict":
        return json.dumps(store.verdict(
            args.get("verdict", ""),
            atom_id=args.get("atom_id", "") or "",
            recall_id=int(args.get("recall_id", 0) or 0),
        ), default=str)
    if tool_name == "atlas_report":
        return json.dumps({"ok": True, "report": store.recall_report(days=int(args.get("days", 7)))}, default=str)
    if tool_name == "atlas_thoughts":
        from .thoughts import consider, funnel

        action = args.get("action", "consider")
        if action == "funnel":
            return json.dumps({"ok": True, "funnel": funnel(store, days=int(args.get("days", 7)))}, default=str)
        t = consider(store, args.get("context", ""), log_miss=bool(args.get("log_miss", False)))
        return json.dumps({"ok": True, "thought": t}, default=str)
    if tool_name == "atlas_wiki":
        from . import wiki as W

        action = args.get("action", "list")
        slug = args.get("slug", "")
        if action == "list":
            return json.dumps({"ok": True, "pages": W.list_pages(store)}, default=str)
        if action == "show":
            page = W.get_page(store, slug) if slug else None
            return json.dumps({"ok": page is not None, "page": page}, default=str)
        if action == "upsert":
            res = W.upsert_page(
                store, slug,
                title=args.get("title") or None,
                summary=args.get("summary") or None,
                body=args.get("body") or None,
                tier=args.get("tier", "public"),
                atom_ids=args.get("atom_ids") or None,
                source_ref="agent:atlas_wiki",
                propose=bool(args.get("propose", False)),
            )
            return json.dumps(res, default=str)
        if action == "add_facts":
            n = W.add_facts(store, slug, args.get("atom_ids") or [])
            return json.dumps({"ok": True, "tagged": n})
        if action == "render":
            path = W.render_page(store, slug)
            return json.dumps({"ok": True, "path": str(path), "content": path.read_text()}, default=str)
        return json.dumps({"ok": False, "error": f"unknown wiki action {action}"})
    if tool_name == "atlas_scenarios":
        from .scenarios import list_scenarios
        from pathlib import Path

        p = args.get("path", "")
        if p:
            target = Path(p)
            if not target.exists() or target.suffix != ".md":
                return json.dumps({"ok": False, "error": f"scenario not found: {p}"})
            return json.dumps({"ok": True, "path": str(target), "content": target.read_text()})
        files = list_scenarios(limit=int(args.get("limit", 20)))
        return json.dumps({"ok": True, "scenarios": files})
    raise NotImplementedError(f"ATLAS provider does not handle tool {tool_name}")
