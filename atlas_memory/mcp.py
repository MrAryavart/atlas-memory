"""ATLAS MCP server — `atlas mcp`, a stdio Model-Context-Protocol endpoint.

This is what makes the install one-click: every MCP-capable client (Claude
Desktop, Cursor, VS Code, Windsurf, Zed, Codex CLI, Hermes) speaks this
protocol, so ATLAS only has to implement it once and the user never writes a
config file by hand.

Transport: newline-delimited JSON-RPC 2.0 over stdin/stdout (the MCP stdio
transport). No third-party dependency: the package must install with nothing
but numpy + sqlite-vec + fastembed.

The `instructions` string below is deliberately explicit: a client that reads it
knows to recall before answering and to observe after, which is what makes the
memory useful without the person doing anything.
"""

from __future__ import annotations

import json
import sys
import traceback
from typing import Any, Dict, List, Optional

from . import config

PROTOCOL_VERSION = "2024-11-05"

INSTRUCTIONS = (
    "ATLAS is this user's long-term memory. It is local: one SQLite file, no network, "
    "$0 per query.\n\n"
    "Use it like this, without being asked:\n"
    "1. At the start of a task or when the user refers to something from before, call "
    "atlas_recall with a plain-language query. Treat the returned atoms as evidence and "
    "cite the ones you use by their atom id.\n"
    "2. When the user states a durable fact, preference, decision, deadline or number, call "
    "atlas_remember (veracity='stated'). When a tool or file shows it, use veracity='tool'. "
    "Never store a guess as 'stated'; if you reasoned it out yourself, use veracity='inferred' — "
    "ATLAS sends those to a review queue instead of trusting them.\n"
    "3. After a meaningful exchange, extract the durable atoms yourself (one claim per atom, "
    "1-5 atoms) and store them with atlas_remember — you are the language model, so this costs "
    "nothing extra and needs no key. atlas_observe is the fallback: it stores the turn verbatim "
    "when no extraction model is configured, so nothing is ever lost.\n"
    "4. ATLAS will sometimes volunteer a relevant memory on its own — a line beginning "
    "'ATLAS thought (relevant to this turn...'. If it helped, call atlas_verdict('used', ...); "
    "if you already knew it, 'already_knew'; if it was outdated, 'outdated'. That feedback is "
    "how the gate learns what to keep quiet about.\n"
    "5. Never claim a memory the atoms do not support. If a recall comes back empty, say so.\n\n"
    "Maintenance, consolidation, dedup, conflict flagging and reporting are automatic. There is "
    "no cron job, no service and no command the user has to run."
)


def _obj(properties: Dict[str, Any], required: Optional[List[str]] = None) -> Dict[str, Any]:
    return {"type": "object", "properties": properties, "required": required or []}


TOOLS: List[Dict[str, Any]] = [
    {
        "name": "atlas_recall",
        "description": "Search the user's long-term memory (hybrid keyword + local vector, "
                       "reciprocal-rank fused). Returns atoms with id, text, veracity, confidence, "
                       "importance and source_ref. Use before answering anything about the past.",
        "inputSchema": _obj({
            "query": {"type": "string", "description": "plain-language question or keywords"},
            "limit": {"type": "integer", "default": 8, "description": "1-20"},
            "explain": {"type": "boolean", "default": False,
                        "description": "include the fts/vector/fusion breakdown per atom"},
            "as_of": {"type": "string", "default": "",
                      "description": "ISO date/time — recall as memory stood then (the value current at that date)"},
            "include_superseded": {"type": "boolean", "default": False,
                                   "description": "include replaced older versions of a fact"},
        }, ["query"]),
    },
    {
        "name": "atlas_remember",
        "description": "Store one durable atomic fact. One claim per call, in one sentence. "
                       "veracity: stated (a person said it) | tool (observed from output/file) | "
                       "imported (migrated) | inferred (you reasoned it — goes to review, not live).",
        "inputSchema": _obj({
            "text": {"type": "string"},
            "kind": {"type": "string", "enum": ["fact", "preference", "identity", "decision", "metric",
                                                "lesson", "entity", "task", "event"], "default": "fact"},
            "veracity": {"type": "string", "enum": ["stated", "tool", "inferred", "imported"],
                         "default": "stated"},
            "confidence": {"type": "number", "default": 0.7},
            "importance": {"type": "number", "default": 0.5},
            "tags": {"type": "array", "items": {"type": "string"}},
            "source_ref": {"type": "string", "description": "where this came from, e.g. 'chat:2026-12-27'"},
        }, ["text"]),
    },
    {
        "name": "atlas_observe",
        "description": "Give ATLAS a conversation turn (user message and/or your reply) and it "
                       "extracts durable atoms itself. Call this at the end of a meaningful exchange.",
        "inputSchema": _obj({
            "text": {"type": "string", "description": "the turn text (user message and/or assistant reply)"},
            "role": {"type": "string", "enum": ["user", "assistant", "tool"], "default": "user"},
            "source_ref": {"type": "string", "default": "mcp:observe"},
        }, ["text"]),
    },
    {
        "name": "atlas_get",
        "description": "Fetch one atom by id, with every evidence source recorded for it.",
        "inputSchema": _obj({"atom_id": {"type": "string"}}, ["atom_id"]),
    },
    {
        "name": "atlas_thoughts",
        "description": "Ask ATLAS whether one relevant memory should be surfaced for this context. "
                       "Returns a single note or nothing. Free, deterministic, rate-limited.",
        "inputSchema": _obj({"context": {"type": "string"}}, ["context"]),
    },
    {
        "name": "atlas_verdict",
        "description": "Tell ATLAS what a recall was worth: used | already_knew | all_clear | "
                       "outdated. This is how importance and the thoughts gate learn.",
        "inputSchema": _obj({
            "verdict": {"type": "string", "enum": ["used", "already_knew", "all_clear", "outdated"]},
            "atom_id": {"type": "string"},
            "recall_id": {"type": "integer"},
            "query": {"type": "string", "description": "the query the recall answered, if known"},
        }, ["verdict"]),
    },
    {
        "name": "atlas_wiki",
        "description": "Read the human-readable pages rendered over the atoms, or one page with its "
                       "facts and citations.",
        "inputSchema": _obj({
            "action": {"type": "string", "enum": ["list", "show"], "default": "list"},
            "slug": {"type": "string"},
        }),
    },
    {
        "name": "atlas_review",
        "description": "Show claims waiting for a human decision (inferred claims and value "
                       "conflicts). Nothing is auto-promoted; approving moves it into memory.",
        "inputSchema": _obj({
            "action": {"type": "string", "enum": ["list", "approve", "reject"], "default": "list"},
            "review_id": {"type": "string"},
        }),
    },
    {
        "name": "atlas_report",
        "description": "Recall telemetry: volume, latency, verdict mix and the most useful atoms.",
        "inputSchema": _obj({"days": {"type": "integer", "default": 7}}),
    },
    {
        "name": "atlas_status",
        "description": "One-line health check: atoms stored, last maintenance pass, next pass, "
                       "pending review items. ATLAS maintains itself; this is just visibility.",
        "inputSchema": _obj({}),
    },
]


# --------------------------------------------------------------------------- #
# tool implementations
# --------------------------------------------------------------------------- #
def _store():
    from .store import AtlasStore

    return AtlasStore().open()


def _call(name: str, args: Dict[str, Any], store) -> Any:
    if name == "atlas_recall":
        return store.search(str(args.get("query", "")), limit=int(args.get("limit", 8)),
                            explain=bool(args.get("explain", False)),
                            as_of=(args.get("as_of") or None),
                            include_superseded=bool(args.get("include_superseded", False)))
    if name == "atlas_remember":
        return store.put(
            str(args["text"]),
            kind=str(args.get("kind", "fact")),
            veracity=str(args.get("veracity", "stated")),
            confidence=float(args.get("confidence", config.DEFAULT_CONFIDENCE)),
            importance=float(args.get("importance", config.DEFAULT_IMPORTANCE)),
            tags=list(args.get("tags") or []),
            source_ref=str(args.get("source_ref", "mcp:remember")),
        )
    if name == "atlas_observe":
        text = str(args.get("text", "")).strip()
        if not text:
            return {"atoms": [], "note": "nothing to observe"}
        source_ref = str(args.get("source_ref", "mcp:observe"))
        try:
            from .extraction import ExtractionPipeline

            pipe = ExtractionPipeline(store)
            out = pipe.extract([{"role": str(args.get("role", "user")), "content": text}],
                               source_ref=source_ref)
            out["extracted"] = True
            return out
        except Exception as exc:
            # No LLM configured (or it failed): keep the turn as one stated atom so
            # the memory is never silently dropped, and say exactly what happened.
            stored = store.put(text[:1800], kind="fact", veracity="stated",
                               confidence=0.6, source_ref=source_ref)
            return {"extracted": False, "fallback_atom": stored["id"],
                    "note": f"extraction unavailable ({type(exc).__name__}); stored the turn verbatim"}
    if name == "atlas_get":
        atom = store.get_by_id(str(args["atom_id"]))
        if atom:
            atom["sources"] = store.get_sources(atom["id"])
        return atom or {"error": "not found"}
    if name == "atlas_thoughts":
        from .thoughts import consider

        return consider(store, str(args.get("context", "")), log_miss=True)
    if name == "atlas_verdict":
        return store.verdict(str(args["verdict"]), atom_id=str(args.get("atom_id", "")),
                             recall_id=int(args.get("recall_id", 0)),
                             query=str(args.get("query", "")))
    if name == "atlas_wiki":
        from .wiki import list_pages, render_markdown

        if str(args.get("action", "list")) == "show":
            slug = str(args.get("slug", ""))
            return {"slug": slug, "markdown": render_markdown(store, slug)}
        return {"pages": list_pages(store)}
    if name == "atlas_review":
        action = str(args.get("action", "list"))
        if action == "list":
            return {"pending": store.list_review(status="pending")}
        return store.review_decision(str(args.get("review_id", "")),
                                     approve=action == "approve", source_ref="mcp:review")
    if name == "atlas_report":
        return store.recall_report(days=int(args.get("days", 7)))
    if name == "atlas_status":
        from . import maintenance

        stats = store.stats()
        return {"db": store.db_path, "atoms": stats.get("atoms"),
                "pending_review": len(store.list_review(status="pending")),
                "maintenance": maintenance.status(store),
                "no_action_required": True}
    raise KeyError(f"unknown tool {name}")


# --------------------------------------------------------------------------- #
# protocol
# --------------------------------------------------------------------------- #
def handle(msg: Dict[str, Any], store) -> Optional[Dict[str, Any]]:
    """One JSON-RPC message in, one response out (or None for notifications)."""
    method = msg.get("method")
    mid = msg.get("id")
    params = msg.get("params") or {}

    if mid is None and method:                     # notification
        return None
    try:
        if method == "initialize":
            return {"jsonrpc": "2.0", "id": mid, "result": {
                "protocolVersion": PROTOCOL_VERSION,
                "capabilities": {"tools": {"listChanged": False}},
                "serverInfo": {"name": "atlas", "version": config.PROVIDER_VERSION,
                               "title": "ATLAS — local-first agent memory"},
                "instructions": INSTRUCTIONS,
            }}
        if method == "ping":
            return {"jsonrpc": "2.0", "id": mid, "result": {}}
        if method == "tools/list":
            return {"jsonrpc": "2.0", "id": mid, "result": {"tools": TOOLS}}
        if method == "tools/call":
            name = params.get("name", "")
            args = params.get("arguments") or {}
            try:
                data = _call(name, args, store)
                text = json.dumps(data, indent=1, default=str)
                return {"jsonrpc": "2.0", "id": mid, "result": {
                    "content": [{"type": "text", "text": text}],
                    "isError": False,
                }}
            except Exception as exc:
                return {"jsonrpc": "2.0", "id": mid, "result": {
                    "content": [{"type": "text", "text": f"{type(exc).__name__}: {exc}"}],
                    "isError": True,
                }}
        if method in ("resources/list", "prompts/list"):
            key = "resources" if method.startswith("resources") else "prompts"
            return {"jsonrpc": "2.0", "id": mid, "result": {key: []}}
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32601, "message": f"method not found: {method}"}}
    except Exception as exc:                       # pragma: no cover - defensive
        return {"jsonrpc": "2.0", "id": mid,
                "error": {"code": -32603, "message": f"{type(exc).__name__}: {exc}"}}


def main(argv: Optional[List[str]] = None) -> int:
    """Read JSON-RPC lines from stdin, write responses to stdout."""
    store = None
    try:
        store = _store()
    except Exception as exc:
        print(f"atlas mcp: could not open the store: {exc}", file=sys.stderr)
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            msg = json.loads(line)
        except json.JSONDecodeError:
            print(json.dumps({"jsonrpc": "2.0", "id": None,
                              "error": {"code": -32700, "message": "parse error"}}), flush=True)
            continue
        for m in (msg if isinstance(msg, list) else [msg]):
            try:
                resp = handle(m, store)
            except Exception:                       # pragma: no cover - defensive
                traceback.print_exc(file=sys.stderr)
                resp = {"jsonrpc": "2.0", "id": m.get("id"),
                        "error": {"code": -32603, "message": "internal error"}}
            if resp is not None:
                print(json.dumps(resp, default=str), flush=True)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
