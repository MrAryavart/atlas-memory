#!/usr/bin/env python3
"""ATLAS CLI — one entrypoint for every phase.

Usage:
  python -m atlas_memory.cli <command> [args]

Commands:
  stats                 atom/review/canvas/surface counts
  recall <query>        L1 hybrid recall (prints JSON)
  persona [rebuild]     print (or rebuild) persona.md
  scenarios [path]      list newest scenarios / print one
  drill <atom_id>       L1 → L2 → source_ref traceability
  review                list pending review queue
  shadow-eval           recall-quality stats from the shadow log
  shadow-log <q>        manually append one shadow entry (testing)
  canvas-new <session>  start a canvas (prints usage)
  import-registry       Source-Registry.md → surface.db
  migrate               Mnemosyne + MEMORY/USER.md → atoms (test DB)
  parity                post-migration traceability report
  health                L4 skill health report
  synth <file>          draft SKILL.md from a problem/solution markdown file
  shadow                enable SHADOW MODE (mnemosyne stays primary, atlas logs)
  cutover               Phase 10 FINAL switch (gated on a passing shadow week)
  rollback              flip provider back to mnemosyne, remove plugin link

Self-sufficient install (nothing to schedule afterwards):
  install               create the store, wire detected AI clients, first pass
  doctor                one-command health check (exit 1 if something needs a look)
  status                human-readable summary
  mcp                   stdio MCP server for any MCP-capable client
  maintain              run a maintenance pass now (it normally runs itself)
  watch                 optional daemon; not required
  uninstall [--purge]   reverse the wiring, keep (or remove) the store
"""

from __future__ import annotations

import json
import sys
from typing import Dict, List


def _store():
    from .store import AtlasStore

    return AtlasStore().open()


def _flags(argv: List[str], allowed: set) -> Dict[str, str]:
    """Tiny --flag value parser for CLI subcommands."""
    out: Dict[str, str] = {}
    i = 0
    while i < len(argv):
        if argv[i] in allowed and i + 1 < len(argv):
            out[argv[i]] = argv[i + 1]
            i += 2
        else:
            i += 1
    return out


def main(argv=None) -> int:
    argv = argv or sys.argv[1:]
    if not argv:
        print(__doc__)
        return 0
    cmd, args = argv[0], argv[1:]

    if cmd == "stats":
        from .surface import surface_list

        s = _store()
        out = {"atoms": s.stats(), "surface_facts": len(surface_list(limit=10000))}
        s.close()
        print(json.dumps(out, indent=2, default=str))

    elif cmd == "recall":
        s = _store()
        print(json.dumps(s.search(" ".join(args) or "test", limit=8), indent=2, default=str))
        s.close()

    elif cmd == "explain":
        s = _store()
        print(json.dumps(s.search(" ".join(args) or "test", limit=8, explain=True, log=False),
                         indent=2, default=str))
        s.close()

    elif cmd == "related":
        # related <atom_id> [--hops N] [--limit N]
        s = _store()
        opts = _flags(args[1:], {"--hops", "--limit"})
        print(json.dumps(s.related(args[0], hops=int(opts.get("--hops", 1)),
                                    limit=int(opts.get("--limit", 25))), indent=2, default=str))
        s.close()

    elif cmd == "history":
        # history <atom_id> — every version of a claim, newest first
        s = _store()
        print(json.dumps(s.history(args[0]) if args else {"error": "atom_id required"}, indent=2, default=str))
        s.close()

    elif cmd == "export":
        s = _store()
        path = args[0] if args else "atlas-export.jsonl"
        n = s.export_jsonl(path)
        print(json.dumps({"ok": True, "atoms": n, "path": path}))
        s.close()

    elif cmd == "import":
        s = _store()
        path = args[0]
        print(json.dumps({"ok": True, **s.import_jsonl(path)}, indent=2))
        s.close()

    elif cmd == "persona":
        from .persona import render_persona
        from . import config

        s = _store()
        if args and args[0] == "rebuild":
            print(render_persona(s))
        path = config.memory_dir() / "persona.md"
        print(path.read_text() if path.exists() else "(no persona.md yet)")
        s.close()

    elif cmd == "scenarios":
        from .scenarios import list_scenarios

        if args:
            print(open(args[0]).read())
        else:
            print("\n".join(list_scenarios()) or "(none)")

    elif cmd == "drill":
        from .shadow import drill_down

        s = _store()
        print(json.dumps(drill_down(s, args[0]), indent=2, default=str))
        s.close()

    elif cmd == "review":
        s = _store()
        print(json.dumps(s.list_review(), indent=2, default=str))
        s.close()

    elif cmd == "thoughts":
        from .thoughts import consider, funnel

        s = _store()
        if args and args[0] == "funnel":
            days = int(args[1]) if len(args) > 1 else 7
            print(json.dumps(funnel(s, days=days), indent=2, default=str))
        else:
            ctx = " ".join(args) or ""
            print(json.dumps(consider(s, ctx, log_miss=True), indent=2, default=str))
        s.close()

    elif cmd == "wiki":
        from . import wiki as W

        s = _store()
        sub = args[0] if args else "list"
        rest = args[1:]
        if sub == "list":
            print(json.dumps(W.list_pages(s), indent=2, default=str))
        elif sub == "show":
            print(json.dumps(W.get_page(s, rest[0]), indent=2, default=str))
        elif sub == "render":
            if rest and rest[0] != "all":
                print(W.render_page(s, rest[0]))
            else:
                for p in W.render_all(s):
                    print(p)
        elif sub == "new":
            slug = rest[0]
            opts = _flags(rest[1:], {"--title", "--summary", "--body", "--tier", "--owner", "--note"})
            res = W.upsert_page(
                s, slug, title=opts.get("--title"), summary=opts.get("--summary"),
                body=opts.get("--body"), tier=opts.get("--tier", "public"),
                owners=[opts["--owner"]] if opts.get("--owner") else None,
                note=opts.get("--note", "create"), source_ref="cli:wiki",
            )
            print(json.dumps({"ok": res["ok"], "slug": res["slug"]}, indent=2))
        elif sub == "facts":
            slug, ids = rest[0], rest[1:]
            print(json.dumps({"tagged": W.add_facts(s, slug, ids)}, indent=2))
        elif sub == "revs":
            print(json.dumps(W.revisions(s, rest[0]), indent=2, default=str))
        else:
            print(f"unknown wiki subcommand: {sub} (list|show|render|new|facts|revs)")
        s.close()

    elif cmd == "report":
        s = _store()
        days = int(args[0]) if args else 7
        print(json.dumps(s.recall_report(days=days), indent=2, default=str))
        s.close()

    elif cmd == "verdict":
        # verdict <used|already_knew|all_clear|outdated> [--atom at_xxx] [--recall N]
        s = _store()
        v = args[0] if args else ""
        atom_id, recall_id = "", 0
        rest = args[1:]
        for i, a in enumerate(rest):
            if a == "--atom" and i + 1 < len(rest):
                atom_id = rest[i + 1]
            if a == "--recall" and i + 1 < len(rest):
                recall_id = int(rest[i + 1])
        print(json.dumps(s.verdict(v, atom_id=atom_id, recall_id=recall_id), indent=2))
        s.close()

    elif cmd == "shadow-eval":
        from .shadow import recall_eval

        s = _store()
        print(json.dumps(recall_eval(s), indent=2, default=str))
        s.close()

    elif cmd == "shadow-log":
        from .shadow import log_shadow

        s = _store()
        log_shadow(s, query=" ".join(args), atlas_results=s.search(" ".join(args) or "test", limit=8))
        print("logged")
        s.close()

    elif cmd == "canvas-new":
        from .canvas import Canvas

        s = _store()
        c = Canvas(s, session_id=args[0] if args else "session")
        print(f"Canvas ready (session={c.session_id}). Use AtlasStore tools to add nodes.")
        s.close()

    elif cmd == "import-registry":
        from .surface import import_source_registry

        path = args[0] if args else "~/Documents/Source-Registry.md"
        print(json.dumps(import_source_registry(path), indent=2))

    elif cmd == "migrate":
        from .migration import import_memory_docs, import_mnemosyne

        s = _store()
        print(json.dumps({"mnemosyne": import_mnemosyne(s), "docs": import_memory_docs(s)}, indent=2))
        s.close()

    elif cmd == "parity":
        from .migration import parity_report

        s = _store()
        print(json.dumps(parity_report(s), indent=2))
        s.close()

    elif cmd == "health":
        from .skills import health_report

        out = health_report()
        print(json.dumps({k: v for k, v in out.items() if k != "worst"}, indent=2))
        print("worst 10:", json.dumps(out.get("worst", [])[:10], indent=2))

    elif cmd == "synth":
        from .skills import synthesize_skill

        text = open(args[0]).read()
        problem, _, solution = text.partition("---")
        print(synthesize_skill(problem.strip(), solution.strip())["draft"])

    elif cmd == "shadow":
        from .cutover import enable_shadow

        print(json.dumps(enable_shadow(), indent=2))

    elif cmd == "cutover":
        from .cutover import cutover

        s = _store()
        print(json.dumps(cutover(s), indent=2, default=str))
        s.close()

    elif cmd == "rollback":
        from .cutover import rollback

        print(json.dumps(rollback(), indent=2))

    elif cmd == "install":
        # One command, nothing else to do. --print-config for clients we do not know.
        from pathlib import Path

        from .installer import install, print_config, summary

        if "--print-config" in args:
            print(print_config())
            return 0
        opts = _flags(args, {"--home", "--clients"})
        home = Path(opts["--home"]).expanduser() if opts.get("--home") else None
        clients = None
        if opts.get("--clients"):
            clients = [c.strip() for c in opts["--clients"].split(",") if c.strip()]
            if clients in (["none"], ["-"]):
                clients = []
        rep = install(home, clients=clients, warm="--no-warm" not in args)
        print(summary(rep))

    elif cmd == "doctor":
        from .installer import doctor

        return 0 if doctor()["ok"] else 1

    elif cmd == "status":
        # A summary a person can read. Nothing here needs action.
        from . import config as _config
        from . import maintenance

        s = _store()
        stats = s.stats()
        m = maintenance.status(s)
        pending = len(s.list_review(status="pending"))
        print(f"ATLAS {_config.PROVIDER_VERSION}")
        print(f"  store        {s.db_path}")
        print(f"  atoms        {stats.get('atoms')}  {stats.get('kinds')}")
        print(f"  review       {pending} item(s) waiting — ignoring them is fine")
        print(f"  maintenance  {m['runs']} pass(es), last {m['last_run'] or 'never'}, "
              f"next due in {m['due_in_hours']}h")
        if m["last_error"]:
            print(f"  last error   {m['last_error']}")
        if m["last_report"]:
            print(f"  last report  {m['last_report']}")
        s.close()

    elif cmd == "uninstall":
        from pathlib import Path

        from .installer import uninstall

        opts = _flags(args, {"--home"})
        home = Path(opts["--home"]).expanduser() if opts.get("--home") else None
        print(json.dumps(uninstall(home, purge="--purge" in args), indent=2, default=str))

    elif cmd == "mcp":
        # stdio MCP server for any MCP-capable client.
        from .mcp import main as mcp_main

        return mcp_main(args)

    elif cmd == "maintain":
        # Normally unnecessary: the pass runs itself when the store is opened.
        from . import maintenance

        s = _store()
        if "--status" in args:
            print(json.dumps(maintenance.status(s), indent=2, default=str))
        else:
            print(json.dumps(maintenance.run(s, force=True, dedup="--no-dedup" not in args),
                             indent=2, default=str))
        s.close()

    elif cmd == "watch":
        # Optional long-running daemon. You never need it: opening the store is enough.
        import time as _time

        from . import maintenance

        hours = 6.0
        for i, a in enumerate(args):
            if a == "--hours" and i + 1 < len(args):
                hours = float(args[i + 1])
        s = _store()
        print(f"atlas watch: maintaining {s.db_path} every ~{hours}h (Ctrl-C to stop)")
        while True:
            try:
                maintenance.run(s, force=True)
            except Exception as exc:
                print(f"maintenance error: {type(exc).__name__}: {exc}")
            _time.sleep(max(60.0, hours * 3600.0))

    else:
        print(f"unknown command: {cmd}\n{__doc__}")
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
