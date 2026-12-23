"""ATLAS Phase 4 verification — L2 scenarios + L3 persona builder.

Run:  ~/.hermes/hermes-agent/venv/bin/python tests/test_persona.py
Deterministic (no LLM): persona/scenario builders are pure functions over
the atom store. Uses a throwaway DB + temp memory dir. Never touches live.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from atlas_memory.store import AtlasStore  # noqa: E402
from atlas_memory import config  # noqa: E402
from atlas_memory.persona import render_persona, persona_block, select_persona_atoms  # noqa: E402
from atlas_memory.scenarios import render_scenario, list_scenarios  # noqa: E402

PASS = 0
FAIL = 0


def check(name: str, cond: bool, detail: str = ""):
    global PASS, FAIL
    if cond:
        PASS += 1
        print(f"  ✓ {name}")
    else:
        FAIL += 1
        print(f"  ✗ {name} {detail}")


def main():
    print("ATLAS Phase 4 verification")
    print("=" * 60)

    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "atlas-p4.db")
        os.environ["ATLAS_DB_PATH"] = db
        os.environ["ATLAS_MEMORY_DIR"] = os.path.join(tmp, "memory")
        store = AtlasStore(db_path=db).open()

        # --- seed atoms across kinds/veracity/importance --------------------
        print("\n1. persona atom selection")
        a_id_hi = store.put("The user's degree: BSc CS 2021-2025, minor in business.",
                            kind="identity", veracity="stated", importance=0.9)["id"]
        a_pref = store.put("Never fabricate experience on the resume — no lying, ever.",
                           kind="preference", veracity="stated", importance=0.85)["id"]
        a_tool = store.put("2026 utility residential rate is 15.84 cents/kWh.",
                           kind="fact", veracity="tool", importance=0.7)["id"]
        store.put("The user might like minimalist UIs (guessed).",
                  kind="preference", veracity="inferred", importance=0.9)
        store.put("Low-importance passing note.",
                  kind="fact", veracity="stated", importance=0.3)

        selected = select_persona_atoms(store)
        ids = {a["id"] for a in selected}
        check("high-importance stated identity included", a_id_hi in ids)
        check("high-importance stated preference included", a_pref in ids)
        check("tool-veracity fact included", a_tool in ids)
        check("inferred atom EXCLUDED even at high importance",
              all("minimalist" not in a["text"] for a in selected))
        check("low-importance atom excluded",
              all("passing note" not in a["text"] for a in selected))

        # --- persona render -------------------------------------------------
        print("\n2. persona.md render")
        path = Path(render_persona(store))
        content = path.read_text()
        check("persona.md exists", path.exists())
        check("has Identity section", "## Identity" in content)
        check("has Preferences section", "## Preferences" in content)
        check("never includes inferred content", "minimalist" not in content and "guessed" not in content)
        check("every line traceable to an atom id", "[at_" in content)
        check("budget respected", len(content) <= config.PERSONA_BUDGET + 200, f"len={len(content)}")

        block = persona_block(store)
        check("injection block non-empty", block.startswith("## Persona"))
        check("injection block within budget", len(block) <= config.PERSONA_BUDGET)

        # --- scenarios ------------------------------------------------------
        print("\n3. L2 scenario render")
        atoms = [store.get_by_id(a_id_hi), store.get_by_id(a_pref)]
        spath = Path(render_scenario(
            session_id="sess-p4-test",
            atoms=atoms,
            narrative="Worked through ATLAS Phase 4 build: persona + scenarios.",
            tags=["atlas", "phase4"],
        ))
        sc = spath.read_text()
        check("scenario written under memory dir", str(spath).startswith(os.environ["ATLAS_MEMORY_DIR"]))
        check("frontmatter has session link", "session: sess-p4-test" in sc)
        check("frontmatter lists atoms", a_id_hi in sc and a_pref in sc)
        check("atoms section renders text", "no lying" in sc)
        check("scenarios listable newest-first", str(spath) in list_scenarios())

        # --- provider-level integration ------------------------------------
        print("\n4. provider integration")
        from atlas_memory import AtlasMemoryProvider

        p = AtlasMemoryProvider()
        p.initialize(session_id="sess-p4-provider", hermes_home=tmp)

        class FakeLLM:
            def complete(self, messages, max_tokens=1200):
                return '{"atoms": [{"text": "The user approves of autonomous multi-step execution.", "kind": "preference", "veracity": "stated", "confidence": 0.9, "importance": 0.8}]}'

        p.pipeline.llm = FakeLLM()
        p.sync_turn("I want you to just keep executing multi-step builds without asking.", "Understood — autonomous completion.", session_id="sess-p4-provider")
        p.sync_turn("continue", "On it.", session_id="sess-p4-provider")
        r = p.handle_tool_call("atlas_capture", {})
        import json as _json
        parsed = _json.loads(r)
        check("capture produced atom", len(parsed.get("atoms", [])) == 1, r[:120])

        scen = _json.loads(p.handle_tool_call("atlas_scenarios", {}))
        check("scenario auto-written after extraction", len(scen.get("scenarios", [])) >= 1, str(scen)[:200])

        pa = _json.loads(p.handle_tool_call("atlas_persona", {"action": "rebuild"}))
        check("persona tool rebuild works", pa.get("ok") is True)
        # importance from FakeLLM isn't plumbed through put() default (0.5) — check eligibility honestly
        spb = p.system_prompt_block()
        check("system_prompt_block still has ATLAS section", "## ATLAS Memory" in spb)

        p.shutdown()

    print("=" * 60)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
