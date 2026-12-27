"""`atlas install` — one command, nothing else to do.

The brief for this module: a person who has never heard of "vector search",
"cron" or "embedding model" runs one line and ends up with working memory in
whatever AI tool they already use. So the installer:

1. creates the store (and the schema) in one owned directory,
2. downloads the local embedding model, so the first recall is instant and offline,
3. wires itself into every AI client it can find (Claude Desktop, Cursor,
   VS Code, Windsurf, Codex CLI, Zed) — with a backup of every file it touches,
4. runs the first maintenance pass so the reports directory and schedule exist,
5. records everything it did in `<home>/install.json` so `atlas uninstall`
   reverses it exactly.

It never edits a file it did not back up, never rewrites a config it cannot
parse, and never touches another tool's settings without a state entry.
"""

from __future__ import annotations

import json
import os
import platform
import shutil
import sys
import time
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from . import config

STATE_FILE = "install.json"

# --------------------------------------------------------------------------- #
# client wiring table
# --------------------------------------------------------------------------- #
def _expand(p: str) -> Path:
    p = p.replace("%APPDATA%", os.environ.get("APPDATA", "~"))
    p = p.replace("%USERPROFILE%", os.environ.get("USERPROFILE", "~"))
    return Path(os.path.expanduser(p))


CLIENTS: Dict[str, Dict[str, Any]] = {
    "claude": {
        "label": "Claude Desktop",
        "kind": "mcpServers",
        "paths": {
            "Darwin": "~/Library/Application Support/Claude/claude_desktop_config.json",
            "Linux": "~/.config/Claude/claude_desktop_config.json",
            "Windows": "%APPDATA%/Claude/claude_desktop_config.json",
        },
    },
    "cursor": {
        "label": "Cursor",
        "kind": "mcpServers",
        "paths": {"Darwin": "~/.cursor/mcp.json", "Linux": "~/.cursor/mcp.json", "Windows": "%USERPROFILE%/.cursor/mcp.json"},
    },
    "windsurf": {
        "label": "Windsurf",
        "kind": "mcpServers",
        "paths": {
            "Darwin": "~/.codeium/windsurf/mcp_config.json",
            "Linux": "~/.codeium/windsurf/mcp_config.json",
            "Windows": "%USERPROFILE%/.codeium/windsurf/mcp_config.json",
        },
    },
    "vscode": {
        "label": "VS Code",
        "kind": "servers",
        "typed": True,
        "paths": {
            "Darwin": "~/Library/Application Support/Code/User/mcp.json",
            "Linux": "~/.config/Code/User/mcp.json",
            "Windows": "%APPDATA%/Code/User/mcp.json",
        },
    },
    "zed": {
        "label": "Zed",
        "kind": "context_servers",
        "zed": True,
        "paths": {"Darwin": "~/.config/zed/settings.json", "Linux": "~/.config/zed/settings.json",
                  "Windows": "%APPDATA%/Zed/settings.json"},
    },
    "codex": {
        "label": "Codex CLI",
        "kind": "toml",
        "paths": {"Darwin": "~/.codex/config.toml", "Linux": "~/.codex/config.toml", "Windows": "%USERPROFILE%/.codex/config.toml"},
    },
    "hermes": {
        "label": "Hermes Agent",
        "kind": "hermes",
        "paths": {"Darwin": "~/.hermes/config.yaml", "Linux": "~/.hermes/config.yaml", "Windows": "%USERPROFILE%/.hermes/config.yaml"},
    },
}


def client_path(name: str) -> Optional[Path]:
    spec = CLIENTS.get(name)
    if not spec:
        return None
    raw = spec["paths"].get(platform.system(), spec["paths"].get("Linux"))
    return _expand(raw) if raw else None


def passthrough_env() -> Dict[str, str]:
    """Env a client must hand to the MCP server.

    Only ATLAS_* settings, and only those actually set at install time: an
    optional LLM (for extraction) and any non-default paths. Silent otherwise.
    """
    out: Dict[str, str] = {}
    for key, value in os.environ.items():
        if key.startswith("ATLAS_LLM_") or key in ("ATLAS_HOME", "ATLAS_DB_PATH", "ATLAS_MEMORY_DIR",
                                                   "ATLAS_EMBEDDING_MODEL", "ATLAS_EMBEDDING_DIM",
                                                   "ATLAS_MAINTENANCE"):
            if value:
                out[key] = value
    return out


def server_entry(name: str) -> Dict[str, Any]:
    spec = CLIENTS[name]
    python = sys.executable
    env = passthrough_env()
    if spec["kind"] == "toml":
        return {"command": python, "args": ["-m", "atlas_memory.mcp"], "env": env}
    if spec.get("zed"):
        return {"command": {"path": python, "args": ["-m", "atlas_memory.mcp"], "env": env}}
    entry: Dict[str, Any] = {"command": python, "args": ["-m", "atlas_memory.mcp"]}
    if env:
        entry["env"] = env
    if spec.get("typed"):
        entry["type"] = "stdio"
    return entry


def hermes_snippet() -> str:
    return (
        "  memory:\n"
        "    provider: atlas\n"
        "    atlas:\n"
        "      db_path: <ATLAS_DB_PATH>\n"
        "      memory_dir: <ATLAS_MEMORY_DIR>\n"
    )


# --------------------------------------------------------------------------- #
# safe file editing
# --------------------------------------------------------------------------- #
def _backup(path: Path, stamp: str) -> Optional[Path]:
    if not path.exists():
        return None
    dest = path.with_name(path.name + f".atlas-backup-{stamp}")
    shutil.copy2(path, dest)
    return dest


def _read_json(path: Path) -> Optional[Dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        text = path.read_text().strip()
        return json.loads(text) if text else {}
    except Exception:
        return None            # unparseable: never rewrite someone's config


def wire_file(path: Path, client: str, *, stamp: str, remove: bool = False) -> Dict[str, Any]:
    """Add or remove the ATLAS server block in one client config file."""
    spec = CLIENTS[client]
    result: Dict[str, Any] = {"client": client, "path": str(path), "changed": False}

    if spec["kind"] == "toml":
        result.update(_wire_toml(path, name="atlas", entry=server_entry(client), stamp=stamp, remove=remove))
        return result
    if spec["kind"] == "hermes":
        # Hermes' memory provider is a plugin, not an MCP server. We never edit
        # the agent's config automatically: we print the block to paste.
        result["note"] = "Hermes uses the atlas memory provider plugin; see `atlas install --print-config`"
        return result

    data = _read_json(path)
    if data is None:
        result["error"] = "existing file is not valid JSON — left untouched"
        return result
    key = spec["kind"]
    block = data.get(key)
    if not isinstance(block, dict):
        block = {}
    if remove:
        if "atlas" not in block:
            result["note"] = "no atlas entry"
            return result
        block.pop("atlas", None)
    else:
        if block.get("atlas") == server_entry(client):
            result["note"] = "already configured"
            return result
        block["atlas"] = server_entry(client)
    data[key] = block

    if path.exists():
        result["backup"] = str(_backup(path, stamp) or "")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n")
    result["changed"] = True
    return result


def _wire_toml(path: Path, *, name: str, entry: Dict[str, Any], stamp: str, remove: bool = False) -> Dict[str, Any]:
    """Minimal, idempotent `[mcp_servers.atlas]` section editor for Codex CLI."""
    out: Dict[str, Any] = {"changed": False}
    text = path.read_text() if path.exists() else ""
    marker = f"[mcp_servers.{name}]"
    lines = text.splitlines()

    def is_atlas_section(line: str) -> bool:
        return line.strip() in (marker, f"[mcp_servers.{name}.env]")

    start = next((i for i, l in enumerate(lines) if l.strip() == marker), None)
    end = None
    if start is not None:
        end = len(lines)
        for i in range(start + 1, len(lines)):
            if lines[i].startswith("[") and not is_atlas_section(lines[i]):
                end = i
                break

    block = [marker, f'command = "{entry["command"]}"',
             "args = [" + ", ".join(f'"{a}"' for a in entry["args"]) + "]"]
    env = entry.get("env") or {}
    if env:
        block.append(f"[mcp_servers.{name}.env]")
        for k in sorted(env):
            block.append(f'{k} = "{env[k]}"')

    if remove and start is None:
        out["note"] = "no atlas section"
        return out
    new_lines = list(lines)
    if start is not None:
        new_lines[start:end] = block if not remove else []
    elif not remove:
        if new_lines and new_lines[-1].strip():
            new_lines.append("")
        new_lines.extend(block)
    if new_lines == lines:
        out["note"] = "already configured"
        return out
    if path.exists():
        out["backup"] = str(_backup(path, stamp) or "")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("\n".join(new_lines).rstrip("\n") + "\n")
    out["changed"] = True
    return out


# --------------------------------------------------------------------------- #
# install / doctor / uninstall
# --------------------------------------------------------------------------- #
def state_path(home: Path) -> Path:
    return Path(home) / STATE_FILE


def load_state(home: Path) -> Dict[str, Any]:
    p = state_path(home)
    if p.exists():
        try:
            return json.loads(p.read_text())
        except Exception:
            return {}
    return {}


def save_state(home: Path, state: Dict[str, Any]) -> None:
    Path(home).mkdir(parents=True, exist_ok=True)
    state_path(home).write_text(json.dumps(state, indent=2, default=str) + "\n")


def detect_clients() -> List[str]:
    found = []
    for name in CLIENTS:
        p = client_path(name)
        if p and (p.exists() or p.parent.exists()):
            found.append(name)
    return found


def warm_model(quiet: bool = True) -> Dict[str, Any]:
    """Download + cache the local embedding model so the first recall is offline."""
    try:
        from .embedding import embed_texts  # type: ignore

        vecs = embed_texts(["atlas warm-up"])
        return {"ok": True, "dim": len(vecs[0]) if vecs else 0}
    except Exception:
        pass
    try:
        from .store import AtlasStore

        s = AtlasStore(db_path=":memory:")
        s.maintenance_on_open = False
        v = s._embed(["atlas warm-up"])          # type: ignore[attr-defined]
        s.close()
        return {"ok": True, "dim": len(v[0]) if v else 0}
    except Exception as exc:
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}",
                "hint": "the model downloads on first use; no action needed if you are offline now"}


def install(
    home: Optional[Path] = None,
    *,
    clients: Optional[List[str]] = None,
    auto: bool = True,
    warm: bool = True,
    first_pass: bool = True,
) -> Dict[str, Any]:
    home = Path(home or config.atlas_home())
    stamp = time.strftime("%Y%m%d-%H%M%S")
    report: Dict[str, Any] = {"home": str(home), "stamp": stamp, "steps": []}

    home.mkdir(parents=True, exist_ok=True)
    (home / "memory").mkdir(parents=True, exist_ok=True)
    (home / "reports").mkdir(parents=True, exist_ok=True)

    db = home / "atlas.db"
    os.environ.setdefault("ATLAS_DB_PATH", str(db))
    os.environ.setdefault("ATLAS_MEMORY_DIR", str(home / "memory"))

    # 1. store + schema
    from .store import AtlasStore

    store = AtlasStore(db_path=str(db))
    store.maintenance_on_open = False
    store.open()
    report["steps"].append({"store": str(db), "atoms": store.stats().get("atoms", 0)})
    report["atoms"] = store.stats().get("atoms", 0)

    # 2. embedding model
    if warm:
        report["model"] = warm_model()
        report["steps"].append({"model": report["model"]})

    # 3. client wiring
    targets = clients if clients is not None else (detect_clients() if auto else [])
    wired, skipped = [], []
    for name in targets:
        p = client_path(name)
        if not p:
            skipped.append({"client": name, "reason": "unknown client"})
            continue
        res = wire_file(p, name, stamp=stamp)
        (wired if res.get("changed") or res.get("note") == "already configured" else skipped).append(res)
    report["wired"] = wired
    report["skipped"] = skipped
    report["steps"].append({"clients_wired": [w.get("client") for w in wired]})

    # 4. first maintenance pass: the schedule and the reports dir exist from day one
    if first_pass:
        try:
            from . import maintenance

            maintenance.force_due(store)
            report["first_maintenance"] = maintenance.run(store, force=True)
            report["steps"].append({"first_maintenance": {
                "report": report["first_maintenance"].get("report_path"),
                "next_due_hours": report["first_maintenance"].get("next_due_in_hours"),
            }})
        except Exception as exc:
            report["first_maintenance_error"] = f"{type(exc).__name__}: {exc}"

    # 5. state for an exact uninstall
    state = load_state(home)
    state.update({
        "installed_at": state.get("installed_at") or time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
        "python": sys.executable,
        "db": str(db),
        "memory_dir": str(home / "memory"),
        "clients": sorted({*(state.get("clients") or []), *targets}),
        "version": config.PROVIDER_VERSION,
    })
    save_state(home, state)
    report["state_file"] = str(state_path(home))
    store.close()
    return report


def doctor(home: Optional[Path] = None, *, quiet: bool = False) -> Dict[str, Any]:
    """One command a non-technical person can run. Prints what is fine."""
    home = Path(home or config.atlas_home())
    checks: List[Dict[str, Any]] = []

    def add(name: str, ok: bool, detail: str = "", fix: str = "") -> None:
        checks.append({"check": name, "ok": bool(ok), "detail": detail, "fix": fix})

    add("python", sys.version_info >= (3, 10), f"{sys.version.split()[0]} (needs 3.10+)")
    try:
        import sqlite_vec  # noqa: F401

        add("vector extension", True, "sqlite-vec loaded")
    except Exception as exc:
        add("vector extension", False, str(exc), "pip install sqlite-vec")

    state = load_state(home)
    db = Path(state.get("db") or home / "atlas.db")
    add("store", db.exists(), str(db), "run `atlas install`")
    add("writable", os.access(db.parent if db.exists() else home, os.W_OK), str(db.parent))

    store = None
    try:
        from .store import AtlasStore

        store = AtlasStore(db_path=str(db))
        store.maintenance_on_open = False
        store.open()
        stats = store.stats()
        add("atoms", True, f"{stats.get('atoms', 0)} stored", "")
        from . import maintenance

        st = maintenance.status(store)
        add("self-maintenance", st["enabled"], f"runs: {st['runs']} · due in {st['due_in_hours']}h · "
                                               f"last error: {st['last_error'] or 'none'}")
        pending = len(store.list_review(status="pending"))
        add("review queue", True, f"{pending} item(s) waiting — nothing breaks if you ignore them")
    except Exception as exc:
        add("store readable", False, f"{type(exc).__name__}: {exc}")
    finally:
        if store is not None:
            try:
                store.close()
            except Exception:
                pass

    wired = []
    for name in state.get("clients") or []:
        p = client_path(name)
        ok = False
        if p and p.exists():
            if CLIENTS[name]["kind"] == "toml":
                ok = "[mcp_servers.atlas]" in p.read_text()
            else:
                data = _read_json(p) or {}
                ok = "atlas" in (data.get(CLIENTS[name]["kind"]) or {})
        wired.append({"client": name, "ok": ok, "path": str(p) if p else ""})
    add("AI clients wired", all(w["ok"] for w in wired) if wired else True,
        ", ".join(f"{w['client']}:{'ok' if w['ok'] else 'missing'}" for w in wired) or "none detected")

    problems = [c for c in checks if not c["ok"]]
    verdict = "Nothing for you to do — ATLAS looks after itself." if not problems else \
              "Something needs a look: " + "; ".join(f"{c['check']} ({c['detail']})" for c in problems)
    out = {"home": str(home), "checks": checks, "wired": wired, "ok": not problems, "verdict": verdict}
    if not quiet:
        for c in checks:
            print(f"{'OK  ' if c['ok'] else 'FIX '} {c['check']:20} {c['detail']}")
        for w in wired:
            print(f"{'OK  ' if w['ok'] else 'FIX '} client:{w['client']:14} {w['path']}")
        print("\n" + verdict)
    return out


def uninstall(home: Optional[Path] = None, *, purge: bool = False) -> Dict[str, Any]:
    home = Path(home or config.atlas_home())
    state = load_state(home)
    stamp = time.strftime("%Y%m%d-%H%M%S")
    out: Dict[str, Any] = {"home": str(home), "removed": [], "kept_db": str(home / "atlas.db")}
    for name in state.get("clients") or []:
        p = client_path(name)
        if p:
            out["removed"].append(wire_file(p, name, stamp=stamp, remove=True))
    sp = state_path(home)
    if sp.exists():
        sp.unlink()
    if purge:
        shutil.rmtree(home, ignore_errors=True)
        out["purged"] = str(home)
    return out


def print_config(python: Optional[str] = None) -> str:
    """A snippet for any client we do not know about."""
    python = python or sys.executable
    block = {
        "mcpServers": {
            "atlas": {"command": python, "args": ["-m", "atlas_memory.mcp"]}
        }
    }
    return json.dumps(block, indent=2)


def summary(report: Dict[str, Any]) -> str:
    lines = [
        "",
        "ATLAS is installed. Nothing else to do.",
        "",
        f"  memory store  {report.get('home')}/atlas.db",
        f"  atoms         {report.get('atoms', 0)}",
        f"  model         {'ready' if (report.get('model') or {}).get('ok') else 'downloads on first use'}",
    ]
    wired = [w.get("client") for w in report.get("wired") or []]
    lines.append(f"  wired into    {', '.join(wired) if wired else 'no client found — see below'}")
    if not wired:
        lines += ["", "Paste this into your AI tool's MCP settings:", "", print_config()]
    fm = report.get("first_maintenance") or {}
    lines += [
        "",
        f"  it checks itself every ~12h (next in {fm.get('next_due_in_hours', '?')}h) — no cron, no service",
        f"  its own reports live in {report.get('home')}/reports/",
        "",
        "Try it: ask your AI tool to remember something, then ask what it knows.",
        "",
    ]
    return "\n".join(lines)
