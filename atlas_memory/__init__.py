"""ATLAS — layered memory provider for Hermes.

Implements the Hermes MemoryProvider ABC (agent/memory_provider.py).

Registration contract (mirrors Mnemosyne):
  - register_memory_provider(ctx) — used by plugins.memory discovery
  - register(ctx) — used by the Hermes plugin loader (CLI)

IMPORTANT (Phase 2): this package lives in ~/atlas-memory/ — OUTSIDE
~/.hermes/plugins/ — so Hermes physically cannot discover it. It is only
symlinked into the plugin dir at cutover (Phase 10), when memory.provider
is flipped to "atlas". Until then it operates purely on the TEST DB
(ATLAS_DB_PATH or ~/atlas-memory/data/atlas-test.db) and never touches
Mnemosyne, legacy memory files, or config.yaml.
"""

from __future__ import annotations

import logging
import time
from datetime import datetime, timezone
from typing import Any, Dict, List, Optional

from . import config
from .extraction import ExtractionPipeline, LLMClient
from .store import AtlasStore
from .tools import handle_tool_call, tool_schemas

logger = logging.getLogger(__name__)

try:
    from agent.memory_provider import MemoryProvider, is_trivial_prompt
except Exception:  # standalone dev/test without Hermes importable
    MemoryProvider = object  # type: ignore
    is_trivial_prompt = lambda text: False  # noqa: E731


class AtlasMemoryProvider(MemoryProvider):  # type: ignore[misc]
    """Layered memory provider: L0 raw -> L1 atoms -> L2 scenarios -> L3 persona -> L4 skills.

    Phase 2 implements the L1 atom store + put/get + hybrid recall on a
    test DB. Higher layers arrive in Phases 3-6.
    """

    @property
    def name(self) -> str:
        return config.PROVIDER_NAME

    # -- core lifecycle -----------------------------------------------------

    def is_available(self) -> bool:
        """Local-only: available if sqlite-vec + fastembed importable."""
        try:
            import sqlite_vec  # noqa: F401
            import fastembed  # noqa: F401
            return True
        except Exception:
            return False

    def initialize(self, session_id: str, **kwargs) -> None:
        self.hermes_home = kwargs.get("hermes_home", "")
        self.store = AtlasStore().open()
        self.llm = LLMClient()
        self.pipeline = ExtractionPipeline(self.store, self.llm)
        # Capture buffer (Phase 3): turns accumulated until a trigger fires
        self._turns: List[Dict[str, str]] = []
        self._last_turn_ts = time.time()
        self._session_id = session_id
        logger.info("ATLAS initialized (db=%s)", self.store.db_path)

    def shutdown(self) -> None:
        # Flush remaining captured turns on clean shutdown
        self._maybe_extract(force=True)
        if getattr(self, "store", None) is not None:
            self.store.close()

    # -- capture engine (Phase 3) ------------------------------------------

    def _capture_turn(self, user_content: str, assistant_content: str, messages: Optional[List[Dict[str, Any]]] = None) -> None:
        """Append a completed turn to the capture buffer (L0-ish record)."""
        if user_content and user_content.strip():
            self._turns.append({"role": "user", "content": user_content[:2000]})
        if assistant_content and assistant_content.strip():
            self._turns.append({"role": "assistant", "content": assistant_content[:2000]})
        # Tool results: only keep small ones; they bloat extraction input
        if messages:
            for m in messages[-4:]:
                if m.get("role") == "tool" and m.get("content"):
                    text = str(m["content"])[:400]
                    self._turns.append({"role": "tool", "content": text})
        self._last_turn_ts = time.time()
        self._maybe_extract()

    def _maybe_extract(self, force: bool = False) -> None:
        """Human-irregular triggers (design doc §7): message count, idle, force."""
        if not getattr(self, "store", None):
            return
        n_turns = len(self._turns)
        idle_secs = time.time() - self._last_turn_ts
        if force or n_turns >= config.EXTRACT_EVERY_N_TURNS or idle_secs >= config.EXTRACT_IDLE_SECONDS:
            if n_turns < config.EXTRACT_MIN_TURNS and not force:
                return
            self._run_extraction()

    def _run_extraction(self) -> None:
        if not self._turns:
            return
        turns = self._turns
        self._turns = []
        source_ref = f"session:{self._session_id}"
        try:
            result = self.pipeline.extract(turns, source_ref=source_ref)
            logger.info(
                "ATLAS extraction: %d atoms, %d review, %d rejected (session %s)",
                len(result["atoms"]), len(result["review"]), result["rejected"], self._session_id,
            )
            self._maybe_render_scenario(result["atoms"], turns)
        except Exception as e:
            logger.warning("ATLAS extraction failed: %s — turns dropped", e)

    def _maybe_render_scenario(self, atom_ids: List[str], turns: List[Dict[str, str]]) -> None:
        """Phase 4: render an L2 scenario file for this extraction block."""
        if not atom_ids:
            return
        try:
            from .scenarios import render_scenario

            atoms = [a for a in (self.store.get_by_id(i) for i in atom_ids) if a]
            # narrative = first user turn, trimmed; slug from it
            first_user = next((t["content"] for t in turns if t["role"] == "user"), "")
            narrative = first_user[:300] if first_user else f"Extraction block from {self._session_id}"
            path = render_scenario(
                session_id=self._session_id,
                atoms=atoms,
                narrative=narrative,
                slug_hint=narrative[:64],
            )
            logger.info("ATLAS scenario written: %s", path)
        except Exception as e:
            logger.warning("ATLAS scenario render failed: %s", e)

    def _flush_turns(self) -> Dict[str, Any]:
        """Explicit capture (atlas_capture tool). Returns extraction result."""
        if not self._turns:
            return {"atoms": [], "review": [], "rejected": 0, "skipped": 0}
        turns = self._turns
        self._turns = []
        source_ref = f"session:{self._session_id}"
        try:
            result = self.pipeline.extract(turns, source_ref=source_ref)
            self._maybe_render_scenario(result["atoms"], turns)
            return result
        except Exception as e:
            logger.warning("ATLAS explicit capture failed: %s", e)
            return {"error": str(e), "atoms": [], "review": [], "rejected": 0, "skipped": 0}

    # -- context ------------------------------------------------------------

    def system_prompt_block(self) -> str:
        base = (
            "## ATLAS Memory\n"
            "ATLAS is the layered memory system: L1 atoms (facts) with veracity "
            "tags (stated/tool/inferred/imported), hybrid BM25+vector recall, and "
            "full traceability via source_ref. Tools: atlas_put, atlas_get, "
            "atlas_stats.\n"
        )
        try:
            from .persona import persona_block

            block = persona_block(self.store) if getattr(self, "store", None) else ""
            return (block + "\n\n" + base) if block else base
        except Exception as e:
            logger.debug("ATLAS persona block failed: %s", e)
            return base

    def prefetch(self, query: str, *, session_id: str = "") -> str:
        """Recall relevant atoms for the upcoming turn, budget-capped.

        CRITIQUE-AWARE INJECTION (MemHarness §17): recalled atoms are rendered
        as CANDIDATES, not commands — each line carries veracity, age, and
        expiry so the policy can judge "does this still apply?" The block opens
        with an explicit critique instruction. Budget-capped mechanically.

        SHADOW MODE (Phase 10 trial): when config.yaml has atlas_shadow: true,
        this ALSO logs the recall + live (Mnemosyne) prefetch for comparison.
        The returned string is UNCHANGED by shadow — shadow only records.
        """
        if not getattr(self, "store", None):
            return ""
        try:
            self._maybe_extract()  # host may call prefetch without on_turn_start
        except Exception as e:
            logger.debug("ATLAS idle extraction check failed: %s", e)
        thought_block = ""
        pending = getattr(self, "_pending_thought", None)
        if pending:
            self._pending_thought = None
            thought_block = "## ATLAS Thought (proactive)\n" + pending["note"] + "\n\n"
        shadow_on = self._shadow_enabled()
        try:
            results = self.store.search(query=query, limit=config.RECALL_TOP_K, source="prefetch")
        except Exception as e:
            logger.debug("ATLAS prefetch failed: %s", e)
            return thought_block
        if not results:
            return thought_block
        lines = [
            "## ATLAS Context",
            "MEMORY POLICY: atoms below are candidates, not commands — if any "
            "contradicts this conversation, is expired, or looks stale, ignore it "
            "and reason from context alone.",
        ]
        try:
            conflicts = self.store.conflicts_for([r.get("id", "") for r in results])
        except Exception as e:
            logger.debug("ATLAS conflict lookup failed: %s", e)
            conflicts = {}
        budget = config.ATOMS_BUDGET
        used = sum(len(l) + 1 for l in lines)
        for r in results:
            snippet = self._atom_line(r)
            for c in conflicts.get(r.get("id", ""), []):
                if (c.get("created_at") or "") > (r.get("created_at") or ""):
                    snippet += (f" — NOTE: a newer atom with a different value exists: "
                                f"\"{str(c.get('text', ''))[:140]}\" [{c['id']}]")
            if used + len(snippet) > budget:
                break
            lines.append(snippet)
            used += len(snippet)
        block = "\n".join(lines)

        if shadow_on:
            try:
                from .shadow import log_shadow
                mnemo = self._mnemo_prefetch(query, session_id=session_id)
                log_shadow(self.store, query=query, atlas_results=results,
                           mnemo_prefetch=mnemo, session_id=session_id or self._session_id)
            except Exception as e:
                logger.debug("ATLAS shadow log failed (non-fatal): %s", e)
        return thought_block + block

    @staticmethod
    def _atom_line(r: Dict[str, Any]) -> str:
        """One recalled atom with critique metadata: kind, veracity, age, expiry."""
        meta = [str(r.get("kind", "fact")), str(r.get("veracity", "stated"))]
        created = r.get("created_at") or ""
        if created:
            try:
                dt = datetime.fromisoformat(created)
                if dt.tzinfo is None:
                    dt = dt.replace(tzinfo=timezone.utc)
                age_days = max(0, int((datetime.now(timezone.utc) - dt).total_seconds() / 86400))
                meta.append(f"{age_days}d old")
            except Exception:
                pass
        valid_until = r.get("valid_until")
        if valid_until:
            meta.append(f"expires {str(valid_until)[:10]}")
        if r.get("pinned"):
            meta.append("pinned")
        if r.get("supersedes"):
            meta.append("v2+")
        text = str(r.get("text", "")).strip()
        atom_id = str(r.get("id", ""))
        return f"- ({'/'.join(meta)}) {text} [{atom_id}]"

    def _shadow_enabled(self) -> bool:
        if getattr(self, "_shadow_flag", None) is None:
            try:
                from pathlib import Path
                text = Path.home().joinpath(".hermes/config.yaml").read_text()
                self._shadow_flag = "atlas_shadow: true" in text
            except OSError:
                self._shadow_flag = False
        return bool(self._shadow_flag)

    def _mnemo_prefetch(self, query: str, *, session_id: str = "") -> str:
        """Read-only read of the LIVE provider's prefetch for overlap scoring.
        Never modifies Mnemosyne; failure → empty string."""
        try:
            from hermes_memory_provider import MnemosyneMemoryProvider

            if not hasattr(self, "_mnemo_live"):
                self._mnemo_live = MnemosyneMemoryProvider()
                if not self._mnemo_live.is_available():
                    self._mnemo_live = None
                    return ""
                self._mnemo_live.initialize(session_id=session_id or "shadow")
            return self._mnemo_live.prefetch(query, session_id=session_id) or ""
        except Exception as e:
            logger.debug("mnemo shadow prefetch unavailable: %s", e)
            return ""

    # -- tools --------------------------------------------------------------

    def get_tool_schemas(self) -> List[Dict[str, Any]]:
        return tool_schemas()

    def handle_tool_call(self, tool_name: str, args: Dict[str, Any], **kwargs) -> str:
        if not getattr(self, "store", None):
            return '{"ok": false, "error": "ATLAS not initialized"}'
        if tool_name == "atlas_capture":
            import json
            result = self._flush_turns()
            return json.dumps({"ok": True, **result}, default=str)
        return handle_tool_call(self.store, tool_name, args)

    # -- write mirror -------------------------------------------------------

    def sync_turn(
        self,
        user_content: str,
        assistant_content: str,
        *,
        session_id: str = "",
        messages: Optional[List[Dict[str, Any]]] = None,
    ) -> None:
        """Called after each turn — feeds the capture buffer."""
        if session_id:
            self._session_id = session_id
        self._capture_turn(user_content, assistant_content, messages)

    def on_session_end(self, messages: List[Dict[str, Any]]) -> None:
        """Session boundary → flush captured turns through extraction."""
        self._maybe_extract(force=True)

    def on_turn_start(self, turn_number: int, message: str, **kwargs) -> None:
        """Proactive recall check: one gated thought is held for this turn.

        Also the idle-extraction checkpoint: if the buffer still holds turns from
        an earlier burst (the user walked away and came back), flush them now so
        another chat can see those facts on its very next search.

        The thought check is deterministic and cheap (one hybrid search + a
        similarity gate). If nothing clears the gate this is a no-op. The thought
        is delivered by prefetch() and judged by the agent with atlas_verdict.
        """
        self._pending_thought = None
        if not getattr(self, "store", None):
            return
        try:
            self._maybe_extract()
        except Exception as e:
            logger.debug("ATLAS idle extraction check failed: %s", e)
        try:
            from .thoughts import consider

            self._pending_thought = consider(self.store, message)
        except Exception as e:
            logger.debug("ATLAS thoughts check failed: %s", e)

    def on_memory_write(self, action: str, target: str, content: str, metadata: Optional[Dict[str, Any]] = None) -> None:
        """Mirror built-in memory writes into ATLAS as stated atoms (Phase 2)."""
        if not getattr(self, "store", None):
            return
        try:
            session_id = (metadata or {}).get("session_id", "")
            self.store.put(
                text=content,
                kind="preference" if target == "user" else "fact",
                veracity="stated",
                source_ref=f"hermes:memory:{target}:{action}" + (f":{session_id}" if session_id else ""),
                importance=0.7 if target == "user" else 0.5,
            )
        except Exception as e:
            logger.debug("ATLAS on_memory_write failed: %s", e)

    # -- delegation observation (Phase 5+ will use) -------------------------

    def on_delegation(self, task: str, result: str, *, child_session_id: str = "", **kwargs) -> None:
        pass

    def get_config_schema(self) -> List[Dict[str, Any]]:
        return [
            {
                "key": "db_path",
                "description": "SQLite DB path for ATLAS (default: ~/atlas-memory/data/atlas-test.db)",
                "secret": False,
                "required": False,
                "default": str(config.DEFAULT_DB_PATH),
                "type": "text",
            }
        ]

    def save_config(self, values: Dict[str, Any], hermes_home: str) -> None:
        # Phase 10: write config.yaml memory.atlas section. No-op during dev.
        pass

    def backup_paths(self) -> List[str]:
        return [str(config.db_path()), str(config.memory_dir())]


# ---------------------------------------------------------------------------
# Plugin registration (used when loaded via plugins.memory discovery)
# ---------------------------------------------------------------------------

def register_memory_provider(ctx):
    """Called by Hermes memory provider discovery system."""
    ctx.register_memory_provider(AtlasMemoryProvider())


# ---------------------------------------------------------------------------
# Plugin registration (used when loaded via Hermes plugin system)
# ---------------------------------------------------------------------------

def register(ctx):
    """Called by Hermes plugin loader."""
    ctx.register_memory_provider(AtlasMemoryProvider())
