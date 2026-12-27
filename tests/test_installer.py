"""One-click install verification — install, doctor, wire, uninstall.

Run:  python3 tests/test_installer.py
Everything happens inside a temp directory and fake client configs: no real
client config is touched, and the live store is never opened.

What is being checked, and why it matters:
  * install creates a store, the report dir and the state file, then runs a first pass
  * a client config is edited only after a backup exists, and the edit is idempotent
  * an unparseable config is left strictly alone
  * uninstall reverses exactly what install did (and only that)
  * doctor reports ok on a healthy install
"""

from __future__ import annotations

import json
import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

TMP = Path(tempfile.mkdtemp(prefix="atlas-install-"))
os.environ["ATLAS_HOME"] = str(TMP / "home")
os.environ["ATLAS_DB_PATH"] = str(TMP / "home" / "atlas.db")
os.environ["ATLAS_MEMORY_DIR"] = str(TMP / "home" / "memory")

from atlas_memory import config, installer  # noqa: E402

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


# a client that writes JSON, and one that writes TOML, both in the temp dir
fake_json = TMP / "client" / "config.json"
fake_toml = TMP / "codex" / "config.toml"
installer.CLIENTS["fakejson"] = {"label": "Fake JSON", "kind": "mcpServers",
                                 "paths": {"Linux": str(fake_json), "Darwin": str(fake_json),
                                           "Windows": str(fake_json)}}
installer.CLIENTS["faketoml"] = {"label": "Fake TOML", "kind": "toml",
                                 "paths": {"Linux": str(fake_toml), "Darwin": str(fake_toml),
                                           "Windows": str(fake_toml)}}

print("test_installer")

# --- install ----------------------------------------------------------------
rep = installer.install(Path(os.environ["ATLAS_HOME"]), clients=[], warm=False, first_pass=True)
home = Path(rep["home"])
check("install created the store", (home / "atlas.db").exists(), str(home))
check("install created the memory dir", (home / "memory").is_dir())
check("install created the reports dir", (home / "reports").is_dir())
check("install ran a first maintenance pass", bool(rep.get("first_maintenance")),
      str(rep.get("first_maintenance_error")))
check("the first pass wrote a report",
      bool((rep.get("first_maintenance") or {}).get("report_path")))
check("install wrote a state file for uninstall", installer.state_path(home).exists())
state = json.loads(installer.state_path(home).read_text())
check("state records the db path", state.get("db", "").endswith("atlas.db"))
check("state records the version", state.get("version") == config.PROVIDER_VERSION)

# --- client wiring: JSON ----------------------------------------------------
check("a missing client config is created", not fake_json.exists())
res = installer.wire_file(fake_json, "fakejson", stamp="s1")
check("first wire changed the file", res["changed"] is True)
data = json.loads(fake_json.read_text())
check("the atlas entry is present", "atlas" in data["mcpServers"])
check("the entry launches the mcp server",
      data["mcpServers"]["atlas"]["args"] == ["-m", "atlas_memory.mcp"])
res2 = installer.wire_file(fake_json, "fakejson", stamp="s2")
check("wiring twice is a no-op", res2["changed"] is False and res2["note"] == "already configured")

fake_json.write_text(json.dumps({"mcpServers": {"other": {"command": "x"}}}, indent=2) + "\n")
res3 = installer.wire_file(fake_json, "fakejson", stamp="s3")
check("wiring again backs the file up", bool(res3.get("backup")) and Path(res3["backup"]).exists())
data = json.loads(fake_json.read_text())
check("the other client's entry survived", "other" in data["mcpServers"])
check("the backup holds the pre-edit content",
      "atlas" not in json.loads(Path(res3["backup"]).read_text())["mcpServers"])
removed = installer.wire_file(fake_json, "fakejson", stamp="s4", remove=True)
check("remove deletes only the atlas entry",
      removed["changed"] and "atlas" not in json.loads(fake_json.read_text())["mcpServers"])
check("a second remove is a no-op", installer.wire_file(fake_json, "fakejson", stamp="s5", remove=True)["changed"] is False)

# --- client wiring: broken + TOML -------------------------------------------
fake_json.write_text("{ this is not json ")
broken = installer.wire_file(fake_json, "fakejson", stamp="s6")
check("an unparseable config is left untouched", broken.get("changed", False) is False and "error" in broken)
check("the broken file is byte-identical", fake_json.read_text() == "{ this is not json ")

t1 = installer.wire_file(fake_toml, "faketoml", stamp="s7")
check("codex-style config gains an mcp_servers section", t1["changed"] and "[mcp_servers.atlas]" in fake_toml.read_text())
check("the toml section points at the mcp module",
      'args = ["-m", "atlas_memory.mcp"]' in fake_toml.read_text())
t2 = installer.wire_file(fake_toml, "faketoml", stamp="s8")
check("toml wiring is idempotent", t2["changed"] is False and t2.get("note") == "already configured")
t3 = installer.wire_file(fake_toml, "faketoml", stamp="s9", remove=True)
check("toml section removed", t3["changed"] and "[mcp_servers.atlas]" not in fake_toml.read_text())

# --- detection + snippet ----------------------------------------------------
detected = installer.detect_clients()
check("detection finds clients whose config dir exists", "fakejson" in detected, str(detected))
check("the manual snippet is valid json",
      "atlas" in json.loads(installer.print_config())["mcpServers"])

# --- doctor -----------------------------------------------------------------
doc = installer.doctor(Path(os.environ["ATLAS_HOME"]), quiet=True)
check("doctor passes on a healthy install", doc["ok"] is True,
      json.dumps([c for c in doc["checks"] if not c["ok"]]))
check("doctor says nothing is required of the user", "Nothing for you to do" in doc["verdict"])

# --- state round-trip: install records clients, uninstall reverses ----------
fake_json.write_text(json.dumps({"mcpServers": {}}, indent=2) + "\n")   # fresh, valid config
rep2 = installer.install(Path(os.environ["ATLAS_HOME"]), clients=["fakejson"], warm=False, first_pass=False)
state = json.loads(installer.state_path(home).read_text())
check("install records the client it wired", "fakejson" in state["clients"])
check("the wired entry is present", "atlas" in json.loads(fake_json.read_text())["mcpServers"])
out = installer.uninstall(Path(os.environ["ATLAS_HOME"]), purge=True)
check("uninstall removed the atlas entry",
      "atlas" not in json.loads(fake_json.read_text())["mcpServers"])
check("uninstall purged the home dir when asked", not home.exists())

print(f"\n{PASS} passed, {FAIL} failed  (tmp: {TMP})")
raise SystemExit(1 if FAIL else 0)
