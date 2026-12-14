"""System 1.2/1.3: turn a conversation's new messages into classified memory candidates.

Two extraction paths, and every candidate says which one produced it (``method``):

* ``model``    -- ``app.llm.chat(...)`` is asked to return a JSON list of candidates, when a model is
  configured and reports ``available``. Real model-quality extraction.
* ``fallback`` -- a deterministic keyword/pattern scan, used whenever no model is configured or the model
  call fails. Never claimed to be model-quality; callers must show the method to the user.

Categories (System 1.4): user_profile, communication_preferences, technical_knowledge, project_memory,
long_term_goals, tool_skill_preferences, previous_solutions, temporary_working_context.
"""
from __future__ import annotations

import json
import re

CATEGORIES = (
    "user_profile", "communication_preferences", "technical_knowledge", "project_memory",
    "long_term_goals", "tool_skill_preferences", "previous_solutions", "temporary_working_context",
)

# (regex over the raw user text, category, importance, confidence, is_confirmed_fact)
_FALLBACK_RULES = [
    (re.compile(r"\b(i prefer|أفضّل|افضل|أحب(?:ذ)?\s+استخدام)\b", re.I), "communication_preferences", 0.6, 0.8, True),
    (re.compile(r"\b(my goal is|هدفي|أريد أن أصل|اطمح)\b", re.I), "long_term_goals", 0.7, 0.7, True),
    (re.compile(r"\b(i use|i work with|أستخدم|أعمل ب|نستخدم)\b", re.I), "technical_knowledge", 0.5, 0.75, True),
    (re.compile(r"\b(my project|مشروعي|نظام مشروعنا|architecture|معمارية|البنية)\b", re.I), "project_memory", 0.65, 0.7, False),
    (re.compile(r"\b(i always|دائماً أفعل|عادة ما|workflow|سير العمل)\b", re.I), "tool_skill_preferences", 0.5, 0.65, False),
    (re.compile(r"\b(worked for me|solved it by|نجح معي|حل المشكلة ب)\b", re.I), "previous_solutions", 0.6, 0.7, True),
    (re.compile(r"\b(i want to learn|أريد أن أتعلم|skill i.?m learning)\b", re.I), "tool_skill_preferences", 0.55, 0.65, False),
    (re.compile(r"\b(correction:|actually,? it.?s|تصحيح:|في الواقع)\b", re.I), "user_profile", 0.7, 0.85, True),
    (re.compile(r"\b(for now|just for today|مؤقتاً|لهذه الجلسة فقط)\b", re.I), "temporary_working_context", 0.4, 0.6, False),
]


def _fallback_extract(messages: list[dict], conversation_id: str, project: str) -> list[dict]:
    out = []
    now_ts = messages[-1].get("ts") if messages else None
    for m in messages:
        if m.get("role") != "user":
            continue
        text = (m.get("content") or "").strip()
        if len(text) < 8:
            continue
        for rx, category, importance, confidence, confirmed in _FALLBACK_RULES:
            if rx.search(text):
                out.append({
                    "category": category, "content": text[:500], "importance": importance,
                    "confidence": confidence, "relevance": 0.6, "status": "confirmed" if confirmed else "inferred",
                    "persistence": "temporary" if category == "temporary_working_context" else "long_term",
                    "project": project, "source_conversation": conversation_id, "timestamp": m.get("ts") or now_ts,
                    "method": "fallback",
                })
                break
    return out


_MODEL_PROMPT = (
    "Extract durable memory candidates from these new chat messages. Return ONLY a JSON array; each item: "
    "{category: one of %s, content: short plain sentence, importance: 0-1, confidence: 0-1, relevance: 0-1, "
    "status: 'confirmed' or 'inferred', persistence: 'long_term' or 'temporary'}. "
    "Only include information useful for future conversations (preferences, goals, tech stack, project facts, "
    "decisions, workflows, tools, known problems, solutions that worked, skills to learn, user corrections). "
    "Never include passwords, API keys, tokens or other secrets. If nothing qualifies, return []."
) % (CATEGORIES,)


def _model_extract(app, messages: list[dict], conversation_id: str, project: str) -> list[dict] | None:
    llm = getattr(app, "llm", None)
    if llm is None or not getattr(llm, "available", False):
        return None
    convo = "\n".join(f"{m.get('role', 'user')}: {m.get('content', '')}" for m in messages if m.get("content"))
    if not convo.strip():
        return []
    try:
        res = llm.chat([{"role": "system", "content": _MODEL_PROMPT}, {"role": "user", "content": convo}])
        text = (res.content or "").strip()
        start, end = text.find("["), text.rfind("]")
        if start == -1 or end == -1:
            return []
        items = json.loads(text[start:end + 1])
    except Exception:  # noqa: BLE001
        return None
    out = []
    now_ts = messages[-1].get("ts") if messages else None
    for it in items if isinstance(items, list) else []:
        if not isinstance(it, dict) or not it.get("content"):
            continue
        cat = it.get("category") if it.get("category") in CATEGORIES else "user_profile"
        out.append({
            "category": cat, "content": str(it["content"])[:500],
            "importance": float(it.get("importance", 0.5)), "confidence": float(it.get("confidence", 0.6)),
            "relevance": float(it.get("relevance", 0.6)),
            "status": it.get("status") if it.get("status") in ("confirmed", "inferred") else "inferred",
            "persistence": it.get("persistence") if it.get("persistence") in ("long_term", "temporary") else "long_term",
            "project": project, "source_conversation": conversation_id, "timestamp": now_ts, "method": "model",
        })
    return out


def extract_candidates(app, messages: list[dict], conversation_id: str = "", project: str = "") -> list[dict]:
    """``messages``: list of {role, content, ts}. Returns a list of candidate dicts (see module docstring)."""
    model_out = _model_extract(app, messages, conversation_id, project)
    if model_out is not None:
        return model_out
    return _fallback_extract(messages, conversation_id, project)
