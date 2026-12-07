"""How long a task may run.

A normal task stops after ``agent.max_steps`` steps (a few minutes of work). A long task runs on a time budget
instead: 8 hours by default (``agent.long_hours``), or exactly what the user asked for ("اشتغل عليها 10 ساعات",
"work on this for 12 hours"), up to ``agent.max_hours`` (72 by default), with ``agent.long_max_steps`` as a safety
cap on steps. The stop button, the emergency stop and every approval work the same in both: a long task is never
a hidden or unattended one.
"""
from __future__ import annotations

import re
import time

_AR_NUM = {"ساعة": 1, "ساعه": 1, "ساعتين": 2, "ساعتان": 2, "ثلاث": 3, "ثلاثة": 3, "اربع": 4, "أربع": 4, "أربعة": 4,
           "اربعة": 4, "خمس": 5, "خمسة": 5, "ست": 6, "ستة": 6, "سبع": 7, "سبعة": 7, "ثمان": 8, "ثماني": 8, "ثمانية": 8,
           "تسع": 9, "تسعة": 9, "عشر": 10, "عشرة": 10}
_DIGITS = str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789")
_NUM_HOURS = re.compile(r"(\d+(?:\.\d+)?)\s*(?:ساعات|ساعة|ساعه|hours?|hrs?\b|h\b)", re.I)
_WORD_HOURS = re.compile(r"(ساعتين|ساعتان|(?:ثلاث|ثلاثة|اربع|أربع|أربعة|اربعة|خمس|خمسة|ست|ستة|سبع|سبعة|ثمان|ثماني|ثمانية|تسع|تسعة|عشر|عشرة)\s*ساع)")
_LONG = re.compile(r"طول الليل|طوال الليل|طول اليوم|طوال اليوم|ساعات طويلة|مهمة طويلة|وقت طويل|مدة طويلة|لين تخلص|"
                   r"حتى تنتهي|all night|all day|for hours|long task|long-running|as long as it takes", re.I)


def requested_hours(goal: str) -> float | None:
    """The hours the user asked for in the request, or None when the request does not ask for a long run."""
    text = str(goal or "").translate(_DIGITS)
    m = _NUM_HOURS.search(text)
    if m:
        return float(m.group(1))
    m = _WORD_HOURS.search(text)
    if m:
        g = m.group(1)
        if g.startswith("ساعت"):
            return 2.0
        n = _AR_NUM.get(re.split(r"\s+|ساع", g)[0])
        return float(n) if n else None
    return None


def plan(goal: str, settings) -> dict:
    """{"long", "hours", "max_steps", "deadline"}: the limits for one task."""
    steps = int(settings.get("agent.max_steps", 40))
    hours = requested_hours(goal)
    if hours is None and not _LONG.search(str(goal or "")):
        return {"long": False, "hours": 0.0, "max_steps": steps, "deadline": None}
    if hours is None:
        hours = float(settings.get("agent.long_hours", 8))
    hours = max(0.05, min(float(hours), float(settings.get("agent.max_hours", 72))))
    return {"long": True, "hours": hours, "max_steps": max(steps, int(settings.get("agent.long_max_steps", 5000))),
            "deadline": time.time() + hours * 3600}


def over(budget: dict) -> bool:
    return bool(budget.get("deadline")) and time.time() >= float(budget["deadline"])
