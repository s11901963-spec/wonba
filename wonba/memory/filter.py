"""System 1.3/1.4: block sensitive content, and decide duplicate/merge/conflict before a candidate is stored.

Similarity method (documented per the task): plain token-overlap (Jaccard) over the same normalize()/stem()
pipeline `wonba/memory/store.py` already uses for Arabic-aware search. No embedding model is required, so this
works fully offline; it is a simple-but-honest approximation of "is this the same fact", not true semantic
similarity.
"""
from __future__ import annotations

import re

from ..core.redact import redact, _PATTERNS as _SECRET_PATTERNS
from .store import normalize, stem

DUP_THRESHOLD = 0.72       # token-overlap above this -> treat as the same fact (merge, don't duplicate)
CONTRADICT_MIN_OVERLAP = 0.35  # share enough context to be "about the same thing" before we call it a conflict

_SENSITIVE_PATTERNS = [
    re.compile(r"\b\d{3}[- ]?\d{2}[- ]?\d{4}\b"),                         # SSN-like
    re.compile(r"\b\d{9,12}\b"),                                          # national id style long digit runs
    re.compile(r"\b(?:\d[ -]*?){13,19}\b"),                               # card-number-like digit runs
    re.compile(r"(?i)\b(?:password|passwd|pwd|api[_-]?key|secret|token)\s*(?:is|=|:)\s*\S+"),
]


def looks_sensitive(text: str) -> str | None:
    """Returns a reason string if `text` looks like a secret or sensitive personal data, else None."""
    if not text:
        return None
    _, n = redact(text)
    if n:
        return "matched a credential/secret pattern"
    for rx in _SENSITIVE_PATTERNS:
        if rx.search(text):
            return "matched a sensitive personal-data pattern (id/card-like number or inline credential)"
    # a single long high-entropy token (random-looking secret) with no spaces
    for tok in text.split():
        if len(tok) >= 24 and re.fullmatch(r"[A-Za-z0-9+/_.\-]{24,}", tok) and re.search(r"\d", tok) and re.search(r"[A-Za-z]", tok):
            return "looks like a long random secret token"
    return None


def _tokens(text: str) -> set:
    n = normalize(text)
    return {stem(t) for t in re.findall(r"\w+", n) if len(t) >= 2}


def jaccard(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    if not ta or not tb:
        return 0.0
    inter = len(ta & tb)
    union = len(ta | tb)
    return inter / union if union else 0.0


def find_best_match(candidate: dict, existing: list[dict]) -> tuple[dict | None, float]:
    """Best-matching existing memory_items row for this candidate's content+project, or (None, 0.0)."""
    best, best_score = None, 0.0
    for row in existing:
        if row.get("project") and candidate.get("project") and row["project"] != candidate["project"]:
            continue
        score = jaccard(candidate["content"], row["content"])
        if score > best_score:
            best, best_score = row, score
    return best, best_score


def decide(candidate: dict, existing: list[dict]) -> dict:
    """Returns one of: {'action': 'refuse', 'reason': ...} | {'action': 'insert'} |
    {'action': 'merge', 'target': row} | {'action': 'conflict', 'target': row}."""
    reason = looks_sensitive(candidate["content"])
    if reason:
        return {"action": "refuse", "reason": reason}
    if candidate.get("importance", 0) < 0.15 or candidate.get("confidence", 0) < 0.15:
        return {"action": "refuse", "reason": "too low importance/confidence to be useful later"}
    match, score = find_best_match(candidate, existing)
    if match is None:
        return {"action": "insert"}
    if score >= DUP_THRESHOLD:
        return {"action": "merge", "target": match, "score": score}
    if score >= CONTRADICT_MIN_OVERLAP:
        # same topic, different content -> possible contradiction; never let a weaker inference beat a
        # confirmed fact
        if match.get("status") == "confirmed" and candidate.get("status") != "confirmed":
            return {"action": "conflict", "target": match, "score": score, "keep": "existing"}
        return {"action": "conflict", "target": match, "score": score, "keep": "candidate"}
    return {"action": "insert"}
