"""ATLAS L1 extraction pipeline — guardrailed, veracity-tagged.

Design doc §7. Two hard rules:

1. **No fabrication**: extraction can ONLY summarize what is present in the
   supplied turns. Anything the LLM "extrapolates" beyond the text is a
   prompt violation → discarded.

2. **Veracity tagging**: stated / tool / inferred. Inferred items and
   anything with confidence < 0.6 land in the review_queue — they are
   NEVER auto-promoted to atoms. This is the anti-fabrication firewall that
   keeps unverified claims out of recall.

The system prompt encodes a bias-neutrality rule: identify BOTH strengths and
weaknesses, never assume either; no framing words that bias ("recurring
failures", "gaps", "cognitive crutch", "procrastination"); never reframe user
self-deprecation or cautious behaviour as pathology. Extraction is descriptive,
not diagnostic.
"""

from __future__ import annotations

import json
import logging
import os
import re
from typing import Any, Dict, List, Optional, Tuple

from . import config
from .store import AtlasStore, VALID_KINDS, VALID_VERACITY

logger = logging.getLogger(__name__)

EXTRACT_SYSTEM_PROMPT = """\
You are the L1 extraction stage of ATLAS, a layered memory system. Your ONLY job
is to extract durable, atomic facts from the conversation turns provided.

STRICT RULES:
1. ONLY extract what is EXPLICITLY present in the turns. NEVER invent facts,
   extrapolate, or add background knowledge. If it isn't in the text, it doesn't
   go in memory.
2. Report BOTH positive and negative signals, BOTH strengths and weaknesses,
   BOTH successes and failures — whatever the text actually supports. Do not
   assume either exists; describe what is there.
3. NEVER use diagnostic or pathologizing framing. Do not label the user's
   behavior as "cognitive crutch", "agent dependency", "procrastination",
   "avoidance", "recurring failures", "gaps", "contradictions", or "no revenue
   loop" unless the user literally said those words. Cautious, deliberate
   behavior is NOT a failure mode.
4. Veracity tagging — this is critical:
   - "stated": the user explicitly said this. Direct, quotable.
   - "tool": observed from tool output, system state, files, or agent actions.
   - "inferred": a generalization the extractor is drawing. ONLY use this for
     genuinely important patterns, and set confidence <= 0.5 — inferred items
     go to the human review queue, never straight to memory.
5. Confidence (0.0-1.0): how sure you are this is a real, durable fact worth
   remembering. Durable = still true in a month. Transient task state is NOT
   memory.
6. Skip: greetings, chit-chat, in-progress task steps, one-off commands,
   anything that will be stale in a week.
7. kind must be one of: preference | fact | identity | decision | metric |
   lesson | entity.

Output ONLY JSON, no prose, no markdown fences:
{"atoms": [{"text": "...", "kind": "...", "veracity": "stated|tool|inferred", "confidence": 0.0, "importance": 0.0}]}

importance (0.0-1.0): how central this is to who the user is. Identity and
core preferences (rules about truth, money, work) are 0.8-1.0; passing
facts 0.4-0.6; trivia below 0.4 (and you should probably skip those).
"""

# Confidence below this → review queue even if veracity is stated/tool
REVIEW_CONFIDENCE_THRESHOLD = 0.6
# Inferred items ALWAYS go to review queue regardless of confidence
INFERRED_ALWAYS_REVIEW = True

# Bias/diagnostic framing that must never appear in extracted atoms
_FORBIDDEN_PATTERNS = [
    r"cognitive crutch", r"agent dependenc", r"procrastinat", r"avoidance",
    r"recurring fail", r"no revenue loop", r"patholog", r"addict",
]


class ExtractionError(Exception):
    pass


class LLMClient:
    """Minimal OpenAI-compatible client.

    Uses Hermes' auxiliary client when available (inherits host model
    config + auth), otherwise falls back to env vars for standalone use:
      ATLAS_LLM_BASE_URL, ATLAS_LLM_API_KEY, ATLAS_LLM_MODEL
    """

    def __init__(self, base_url: str = "", api_key: str = "", model: str = ""):
        self.base_url = base_url or os.environ.get("ATLAS_LLM_BASE_URL", "")
        self.api_key = api_key or os.environ.get("ATLAS_LLM_API_KEY", "")
        self.model = model or os.environ.get("ATLAS_LLM_MODEL", "")

    def _host_call(self, messages: List[Dict[str, str]], max_tokens: int) -> Optional[str]:
        """Try Hermes auxiliary client first."""
        try:
            from agent.auxiliary_client import call_llm
            resp = call_llm(task="memory", messages=messages, temperature=0.1,
                            max_tokens=max_tokens, timeout=60)
            if resp is None:
                return None
            content = resp
            if isinstance(resp, dict):
                content = resp.get("content") or resp.get("text") or ""
            if hasattr(resp, "choices") and resp.choices:
                content = resp.choices[0].message.content
            return str(content) if content else None
        except Exception as e:
            logger.debug("host call_llm unavailable: %s", e)
            return None

    def complete(self, messages: List[Dict[str, str]], max_tokens: int = 1200) -> str:
        # 1) Hermes host path
        host = self._host_call(messages, max_tokens)
        if host:
            return host
        # 2) Standalone env path
        if not (self.base_url and self.api_key and self.model):
            raise ExtractionError(
                "no LLM available: host call_llm failed and ATLAS_LLM_BASE_URL/API_KEY/MODEL not set"
            )
        import urllib.request

        url = self.base_url.rstrip("/") + "/chat/completions"
        body = json.dumps({
            "model": self.model,
            "messages": messages,
            "temperature": 0.1,
            "max_tokens": max_tokens,
        }).encode()
        req = urllib.request.Request(url, data=body, headers={
            "Content-Type": "application/json",
            "Authorization": f"Bearer {self.api_key}",
        })
        with urllib.request.urlopen(req, timeout=90) as resp:
            data = json.loads(resp.read().decode())
        return data["choices"][0]["message"]["content"]


def _parse_llm_json(text: str) -> List[Dict[str, Any]]:
    """Parse LLM output tolerantly: strip fences, find the JSON object."""
    if not text:
        raise ExtractionError("empty LLM response")
    cleaned = re.sub(r"```(?:json)?", "", text).strip()
    # Find first { ... last }
    start, end = cleaned.find("{"), cleaned.rfind("}")
    if start == -1 or end == -1 or end <= start:
        raise ExtractionError(f"no JSON object in LLM response: {text[:200]!r}")
    try:
        data = json.loads(cleaned[start:end + 1])
    except json.JSONDecodeError as e:
        raise ExtractionError(f"invalid JSON from LLM: {e}") from e
    atoms = data.get("atoms", []) if isinstance(data, dict) else data
    if not isinstance(atoms, list):
        raise ExtractionError("LLM response 'atoms' is not a list")
    return atoms


def _validate_atom(candidate: Dict[str, Any]) -> Optional[Dict[str, Any]]:
    """Validate + sanitize one candidate atom. Returns None if invalid."""
    text = str(candidate.get("text", "")).strip()
    kind = str(candidate.get("kind", "fact")).strip()
    veracity = str(candidate.get("veracity", "")).strip().lower()
    try:
        confidence = float(candidate.get("confidence", 0.5))
    except (TypeError, ValueError):
        confidence = 0.5
    try:
        importance = float(candidate.get("importance", -1.0))
    except (TypeError, ValueError):
        importance = -1.0
    if not text or len(text) < 12:
        return None
    if kind not in VALID_KINDS:
        kind = "fact"
    if veracity not in VALID_VERACITY:
        veracity = "inferred"  # unknown tags are suspect → review
    confidence = max(0.0, min(1.0, confidence))
    if importance < 0.0:
        # Fallback heuristic: durable identity/preferences score higher so the
        # persona layer populates organically from extraction alone.
        base = 0.55 if kind in {"identity", "preference"} else 0.5
        importance = base + (confidence - 0.6) * 0.75
    importance = max(0.0, min(1.0, importance))
    # Guardrail: reject atoms carrying pathologizing framing
    lowered = text.lower()
    if any(re.search(p, lowered) for p in _FORBIDDEN_PATTERNS):
        logger.warning("rejected atom with forbidden framing: %r", text[:80])
        return None
    return {"text": text, "kind": kind, "veracity": veracity, "confidence": confidence, "importance": importance}


class ExtractionPipeline:
    """Runs guardrailed extraction on captured turns and routes output.

    Route rules:
      - stated/tool with confidence >= 0.6  → atom (immediate)
      - inferred (always) OR confidence < 0.6 → review_queue (never auto)
    """

    def __init__(self, store: AtlasStore, llm: Optional[LLMClient] = None):
        self.store = store
        self.llm = llm or LLMClient()

    def extract(self, turns: List[Dict[str, str]], *, source_ref: str) -> Dict[str, Any]:
        """Extract atoms from a list of turns.

        turns: [{"role": "user"|"assistant"|"tool", "content": "..."}]
        Returns {"atoms": [...], "review": [...], "rejected": n, "skipped": n}
        """
        if not turns:
            return {"atoms": [], "review": [], "rejected": 0, "skipped": 0}

        transcript = "\n".join(
            f"<{t.get('role', '?')}> {t.get('content', '')[:1200]}"
            for t in turns[-30:]  # last 30 turns max
        )
        user_msg = (
            f"Extract durable atoms from this conversation transcript.\n"
            f"Session source: {source_ref}\n\nTRANSCRIPT:\n{transcript}"
        )
        response = self.llm.complete(
            [
                {"role": "system", "content": EXTRACT_SYSTEM_PROMPT},
                {"role": "user", "content": user_msg},
            ],
            max_tokens=1400,
        )
        candidates = _parse_llm_json(response)

        atoms, review = [], []
        rejected = 0
        for raw in candidates:
            atom = _validate_atom(raw)
            if atom is None:
                rejected += 1
                continue
            if (atom["veracity"] == "inferred" and INFERRED_ALWAYS_REVIEW) or \
               atom["confidence"] < REVIEW_CONFIDENCE_THRESHOLD:
                review.append(
                    self.store.add_review(
                        atom["text"], kind=atom["kind"], veracity=atom["veracity"],
                        confidence=atom["confidence"], source_ref=source_ref,
                    )
                )
            else:
                stored = self.store.put(
                    atom["text"], kind=atom["kind"], veracity=atom["veracity"],
                    confidence=atom["confidence"], source_ref=source_ref,
                    importance=atom["importance"],
                )
                atoms.append(stored)

        return {
            "atoms": [a["id"] for a in atoms],
            "review": [r["id"] for r in review],
            "rejected": rejected,
            "skipped": len(candidates) - len(atoms) - len(review) - rejected,
        }
