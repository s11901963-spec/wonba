"""The five model levels a customer picks from. The real model behind each level stays hidden.

A level is a model choice plus how hard it thinks and how long it may answer:
  max     the strongest model with its deepest thinking
  strong  the strongest model at its normal thinking
  medium  a balanced model
  light   a lighter model, little thinking
  fast    the quickest answer, almost no thinking
"""
from __future__ import annotations

LEVELS = ("max", "strong", "medium", "light", "fast")
LABELS_AR = {"max": "ماكس", "strong": "قوي", "medium": "متوسط", "light": "خفيف", "fast": "سريع"}
HINTS_AR = {"max": "أقوى تفكير لأصعب المهام، وأبطأ", "strong": "قوي لأغلب المهام", "medium": "متوازن",
            "light": "أخف وأسرع", "fast": "أسرع رد"}
DEFAULT_LEVEL = "medium"

# effort: tried in order until the provider accepts one, then without it (a provider that rejects the option
# still answers). OpenAI-compatible APIs take it as reasoning_effort, Google's API as thinkingLevel, a local
# llama.cpp server as the chat template's enable_thinking switch.
PROFILE = {
    "max": {"effort": ("max", "high"), "max_tokens": 16000},
    "strong": {"effort": (), "max_tokens": 8000},
    "medium": {"effort": (), "max_tokens": 6000},
    "light": {"effort": ("low",), "max_tokens": 4000},
    "fast": {"effort": ("minimal", "low"), "max_tokens": 2000},
}


def normalize(level: str | None) -> str:
    """'ماكس', 'MAX', 'wonba-max' -> 'max'; unknown -> ''."""
    s = (level or "").strip().lower().removeprefix("wonba-")
    if s in LEVELS:
        return s
    return next((k for k, v in LABELS_AR.items() if v == s), "")


def nearest(level: str, available) -> str | None:
    """The available level closest to the one asked for; on a tie the stronger one."""
    have = [x for x in LEVELS if x in set(available)]
    if not have:
        return None
    want = LEVELS.index(normalize(level) or DEFAULT_LEVEL)
    return min(have, key=lambda x: (abs(LEVELS.index(x) - want), LEVELS.index(x)))


def gemini_level(effort: str) -> str:
    """Google's thinkingLevel value for an effort."""
    return "high" if effort == "max" else effort


def llama_thinking(effort: str) -> bool | None:
    """A local llama.cpp model's enable_thinking for an effort (None: leave the model's default)."""
    return True if effort in ("max", "high") else False if effort in ("minimal", "low") else None


def menu() -> list[dict]:
    return [{"id": x, "label": LABELS_AR[x], "hint": HINTS_AR[x]} for x in LEVELS]
