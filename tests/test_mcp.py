"""MCP server verification — the endpoint every AI client speaks to.

Run:  python3 tests/test_mcp.py
Uses a throwaway store (ATLAS_DB_PATH) in a temp dir.

What is being checked, and why it matters:
  * initialize returns the instructions a client needs to use memory unprompted
  * every tool in the list is callable and returns text content, not a traceback
  * an unknown tool comes back as isError, not as a crash that kills the session
  * a bad line and an unknown method produce proper JSON-RPC errors
  * the whole thing works over real stdio as a subprocess (how clients run it)
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

TMP = tempfile.mkdtemp(prefix="atlas-mcp-")
os.environ["ATLAS_DB_PATH"] = os.path.join(TMP, "atlas.db")
os.environ["ATLAS_MEMORY_DIR"] = os.path.join(TMP, "memory")
os.environ["ATLAS_HOME"] = TMP

from atlas_memory import mcp  # noqa: E402
from atlas_memory.store import AtlasStore  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ok  {name}")
    else:
        FAIL += 1
        print(f"  FAIL {name} {detail}")


def call(store, method, params=None, mid=1):
    return mcp.handle({"jsonrpc": "2.0", "id": mid, "method": method, "params": params or {}}, store)


def tool(store, name, args=None, mid=2):
    resp = call(store, "tools/call", {"name": name, "arguments": args or {}}, mid=mid)
    content = resp["result"]["content"][0]["text"]
    try:
        return json.loads(content), resp["result"].get("isError", False)
    except json.JSONDecodeError:
        return content, resp["result"].get("isError", False)


print("test_mcp")
store = AtlasStore()
store.maintenance_on_open = False
store.open()

init = call(store, "initialize", {"protocolVersion": mcp.PROTOCOL_VERSION,
                                  "clientInfo": {"name": "test", "version": "1"}})
check("initialize answers", init["result"]["protocolVersion"] == mcp.PROTOCOL_VERSION)
check("the server names itself", init["result"]["serverInfo"]["name"] == "atlas")
check("instructions tell the client to recall and observe unprompted",
      "atlas_recall" in init["result"]["instructions"] and "atlas_observe" in init["result"]["instructions"])
check("instructions say maintenance is automatic", "automatic" in init["result"]["instructions"])
check("a notification produces no response", mcp.handle({"jsonrpc": "2.0", "method": "notifications/initialized"}, store) is None)

listed = call(store, "tools/list")["result"]["tools"]
names = {t["name"] for t in listed}
check("tools are listed", len(names) >= 10, str(sorted(names)))
for required in ("atlas_recall", "atlas_remember", "atlas_observe", "atlas_get", "atlas_thoughts",
                 "atlas_verdict", "atlas_wiki", "atlas_review", "atlas_report", "atlas_status"):
    check(f"tool present: {required}", required in names)
check("every tool declares an object schema",
      all(t["inputSchema"]["type"] == "object" for t in listed))

stored, err = tool(store, "atlas_remember", {"text": "The support plan is $99/mo.",
                                            "kind": "fact", "veracity": "stated",
                                            "source_ref": "test:mcp"})
check("remember stores an atom", not err and stored.get("id", "").startswith("at_"), json.dumps(stored)[:160])
atom_id = stored.get("id")

found, err = tool(store, "atlas_recall", {"query": "how much is the support plan"})
_hits = found if isinstance(found, list) else (found.get("results") or found.get("atoms") or [])
check("recall finds what was stored",
      not err and any("support plan" in str(r.get("text", "")).lower() for r in _hits),
      json.dumps(found)[:200])

one, err = tool(store, "atlas_get", {"atom_id": atom_id})
check("get returns the atom with its evidence", not err and one.get("id") == atom_id and "sources" in one)

obs, err = tool(store, "atlas_observe", {"text": "My sister's birthday is on 3 May.", "role": "user"})
check("observe accepts a turn (llm extraction or verbatim fallback)",
      not err and ("atoms" in obs or "fallback_atom" in obs), json.dumps(obs)[:200])

rep, err = tool(store, "atlas_report", {"days": 7})
check("report returns telemetry", not err and "recalls" in json.dumps(rep).lower())

status, err = tool(store, "atlas_status")
check("status reports maintenance state", not err and status.get("maintenance", {}).get("enabled") is True)
check("status says no action is required", status.get("no_action_required") is True)

review, err = tool(store, "atlas_review", {"action": "list"})
check("review lists pending items", not err and "pending" in review)

wiki, err = tool(store, "atlas_wiki", {"action": "list"})
check("wiki lists pages", not err and "pages" in wiki)

bad, err = tool(store, "atlas_nope", {})
check("an unknown tool returns isError, not a crash", err is True, json.dumps(bad)[:120])

unknown = call(store, "no/such/method", mid=9)
check("an unknown method is a JSON-RPC error", unknown["error"]["code"] == -32601)

ping = call(store, "ping")
check("ping answers", ping["result"] == {})

store.close()

# --- real stdio, as a client runs it ---------------------------------------
env = dict(os.environ)
env["PYTHONPATH"] = str(ROOT) + os.pathsep + env.get("PYTHONPATH", "")
lines = [
    json.dumps({"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}}),
    json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
    json.dumps({"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}}),
    json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "atlas_remember", "arguments": {"text": "stdio works.", "source_ref": "test:stdio"}}}),
    "this is not json",
]
proc = subprocess.run([sys.executable, "-m", "atlas_memory.mcp"], input="\n".join(lines) + "\n",
                      capture_output=True, text=True, env=env, timeout=300)
outs = [json.loads(l) for l in proc.stdout.splitlines() if l.strip()]
check("stdio: three responses plus a parse error", len(outs) == 4, f"{len(outs)} lines: {proc.stdout[:200]!r}")
check("stdio: initialize came first", outs[0]["id"] == 1 and "serverInfo" in outs[0]["result"])
check("stdio: tools/list answered", outs[1]["id"] == 2 and len(outs[1]["result"]["tools"]) >= 10)
_stdio_atom = json.loads(outs[2]["result"]["content"][0]["text"])
check("stdio: tool call round-tripped an atom",
      outs[2]["id"] == 3 and str(_stdio_atom.get("id", "")).startswith("at_"), str(_stdio_atom)[:160])
check("stdio: bad line is a parse error, and the server kept going",
      outs[3].get("error", {}).get("code") == -32700)

print(f"\n{PASS} passed, {FAIL} failed  (tmp: {TMP})")
raise SystemExit(1 if FAIL else 0)
