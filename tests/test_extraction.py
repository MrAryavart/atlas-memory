"""ATLAS Phase 3 verification — guardrailed extraction + capture engine.

Run:  ~/.hermes/hermes-agent/venv/bin/python tests/test_extraction.py
Uses a FakeLLM (no network) + throwaway test DB. Never touches the live system.
"""

from __future__ import annotations

import os
import sys
import tempfile

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from atlas_memory.store import AtlasStore  # noqa: E402
from atlas_memory.extraction import ExtractionPipeline, EXTRACT_SYSTEM_PROMPT  # noqa: E402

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


class FakeLLM:
    """Deterministic fake — returns canned JSON; records the prompt for assertions."""

    def __init__(self, response: str):
        self.response = response
        self.last_prompt = ""
        self.calls = 0

    def complete(self, messages, max_tokens: int = 1200) -> str:
        self.calls += 1
        self.last_prompt = messages[0]["content"] + "\n---\n" + messages[1]["content"]
        return self.response


GOOD_RESPONSE = """{"atoms": [
  {"text": "The user wants a full analysis before any trade is placed.", "kind": "preference", "veracity": "stated", "confidence": 0.95},
  {"text": "The 2026 utility rate is 15.84 cents per kWh.", "kind": "fact", "veracity": "tool", "confidence": 0.9},
  {"text": "The user might prefer shorter trading intervals based on this session.", "kind": "preference", "veracity": "inferred", "confidence": 0.4},
  {"text": "Something vague.", "kind": "fact", "veracity": "stated", "confidence": 0.1},
  {"text": "x", "kind": "fact", "veracity": "stated", "confidence": 0.9}
]}"""


def main():
    print("ATLAS Phase 3 verification")
    print("=" * 60)

    with tempfile.TemporaryDirectory() as tmp:
        db = os.path.join(tmp, "atlas-p3.db")
        store = AtlasStore(db_path=db).open()

        # ISOLATION: section 5 constructs AtlasMemoryProvider() with NO args,
        # which reads config defaults — unless these env vars point at the
        # temp dir, the FakeLLM fixture pollutes the LIVE db (fake atoms with
        # source_ref "session:sess-capture") and writes fake scenario files
        # into the real memory dir. See skill pitfall: test DB isolation.
        os.environ["ATLAS_DB_PATH"] = os.path.join(tmp, "atlas-p5.db")
        os.environ["ATLAS_MEMORY_DIR"] = os.path.join(tmp, "memory")

        # --- 1. prompt guardrails present ----------------------------------
        print("\n1. guardrail prompt content")
        check("identifies BOTH strengths and weaknesses",
              "BOTH positive and negative" in EXTRACT_SYSTEM_PROMPT or "both" in EXTRACT_SYSTEM_PROMPT.lower())
        check("no pathologizing framing instruction",
              "cognitive crutch" in EXTRACT_SYSTEM_PROMPT)
        check("veracity rules defined", "stated" in EXTRACT_SYSTEM_PROMPT and "inferred" in EXTRACT_SYSTEM_PROMPT)
        check("no-fabrication rule", "NEVER invent" in EXTRACT_SYSTEM_PROMPT)
        check("durability filter", "stale in a week" in EXTRACT_SYSTEM_PROMPT)

        # --- 2. routing: stated/tool high-confidence → atoms ----------------
        print("\n2. veracity routing")
        pipe = ExtractionPipeline(store, FakeLLM(GOOD_RESPONSE))
        result = pipe.extract(
            [{"role": "user", "content": "I want analysis before trades."},
             {"role": "assistant", "content": "Understood — full analysis first."}],
            source_ref="session:test-p3:1",
        )
        check("stated+tool atoms promoted", len(result["atoms"]) == 2, str(result))
        review_items = store.list_review()
        check("inferred item routed to review (not atoms)",
              any(r["veracity"] == "inferred" for r in review_items), str(review_items))
        check("low-confidence stated went to review", len(review_items) == 2, str(review_items))
        check("tiny/invalid atoms rejected", result["rejected"] == 1, str(result))
        check("skipped counted", result["skipped"] >= 0)

        review = store.list_review()
        check("review item veracity preserved (inferred)", review[0]["veracity"] == "inferred")
        check("review item has source_ref", review[0]["source_ref"] == "session:test-p3:1")

        # --- 3. review decision ---------------------------------------------
        print("\n3. review decision")
        dec = store.review_decision(review[0]["id"], approve=True)
        check("approve promotes to atom", dec["ok"] and "atom_id" in dec, str(dec))
        check("atom now searchable", len(store.search("shorter trading intervals")) >= 1)
        dec2 = store.review_decision(review[1]["id"], approve=False)
        check("reject marks rejected", dec2["ok"] and dec2["action"] == "rejected", str(dec2))
        check("rejected never becomes atom", all("Something vague" not in a["text"] for a in store.search("vague")))

        # --- 4. forbidden framing filtered ----------------------------------
        print("\n4. forbidden framing guardrail")
        bad = FakeLLM('{"atoms": [{"text": "The user shows cognitive crutch and agent dependency patterns.", "kind": "fact", "veracity": "inferred", "confidence": 0.9}]}')
        pipe2 = ExtractionPipeline(store, bad)
        res2 = pipe2.extract([{"role": "user", "content": "test"}], source_ref="session:test-p3:2")
        check("pathologizing atom rejected", res2["rejected"] == 1, str(res2))

        # --- 5. capture engine triggers --------------------------------------
        print("\n5. capture engine (provider-level)")
        from atlas_memory import AtlasMemoryProvider
        p = AtlasMemoryProvider()
        p.initialize(session_id="sess-capture", hermes_home=tmp)
        # swap in the fake LLM
        p.pipeline.llm = FakeLLM(GOOD_RESPONSE)

        # small buffer: no extraction yet (below min turns)
        p.sync_turn("hello", "hi there", session_id="sess-capture")
        p.sync_turn("more context", "ok", session_id="sess-capture")
        check("no extraction below min turns", p.pipeline.llm.calls == 0, f"calls={p.pipeline.llm.calls}")

        # explicit capture tool flushes
        r = p.handle_tool_call("atlas_capture", {})
        import json as _json
        parsed = _json.loads(r)
        check("atlas_capture flushes buffer", parsed.get("ok") is True and p.pipeline.llm.calls == 1, r[:120])

        # message-count trigger: push 40 turns
        for i in range(40):
            p.sync_turn(f"turn {i} about portfolio strategy", "ok", session_id="sess-capture")
        check("message-count trigger fired extraction", p.pipeline.llm.calls >= 2, f"calls={p.pipeline.llm.calls}")

        # session end force-flush
        p.on_session_end(messages=[])
        check("session-end force flush", p.pipeline.llm.calls >= 3, f"calls={p.pipeline.llm.calls}")

        # idle trigger: turns buffered before a gap are flushed at the next turn start
        import time as _time
        before_idle = p.pipeline.llm.calls
        p.sync_turn("the bread price moved to 3.15", "noted", session_id="sess-capture")
        p.sync_turn("and the loaf size is 600g", "ok", session_id="sess-capture")
        from atlas_memory import config as _cfg
        p._last_turn_ts = _time.time() - _cfg.EXTRACT_IDLE_SECONDS - 5
        p.on_turn_start(1, "back after a break")
        check("idle gap triggers extraction at turn start",
              p.pipeline.llm.calls > before_idle, f"calls={p.pipeline.llm.calls}")
        # cross-chat: another session's store sees the flushed atoms immediately
        other = AtlasStore(db_path=os.environ["ATLAS_DB_PATH"]).open()
        hits = other.search("portfolio strategy", limit=5, log=False)
        check("another session sees the extracted atoms", len(hits) > 0, f"hits={len(hits)}")
        other.close()

        # review queue tool
        rq = p.handle_tool_call("atlas_review_queue", {"status": "pending"})
        check("review queue tool works", '"items"' in rq, rq[:120])

        p.shutdown()

    print("=" * 60)
    print(f"RESULT: {PASS} passed, {FAIL} failed")
    sys.exit(1 if FAIL else 0)


if __name__ == "__main__":
    main()
