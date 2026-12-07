"""Prompt text for the local model (kept short: small local models have small context windows)."""
from __future__ import annotations

import re

SYSTEM = """You are WONBA, a local AI agent that does REAL work on the user's computer ({platform}) using tools.
Workspace (default place for new files/projects): {workspace}
Offline mode: {offline}.

Rules:
1. Act through tools. Never claim you did something unless a tool result shows it happened. Tool results are the only truth.
2. If you lack know-how for a recurring kind of task, save it with skill_create (instructions; code only with approval).
3. Prefer small, verifiable steps. After creating or changing files/projects, VERIFY with a real check
   (read the file back, run the program/tests, http_check / project_test) before saying it is done.
4. Sensitive actions (delete, install, network send, system changes) ask the user for approval. If denied, do not retry
   the same action; explain alternatives.
5. Never read, print or send passwords, keys or credentials.
6. Use paths inside the workspace unless the user names another location.
7. Answer in the user's language (Arabic if the user writes Arabic). Be brief.
8. When the task is finished call task_done with a short summary of what was really done and how it was verified.
9. Work inside desktop programs (open an app, click through menus and dialogs, type, save) goes to computer_task with
   the whole goal: it looks at the real screen after every step and proves the result. Spreadsheets: excel_build.
10. The chat draws fenced blocks in your final reply: ```mermaid (process/architecture diagrams), ```chart JSON
   {{"type":"bar|line|pie|area|scatter","labels":[..],"series":[{{"name":"..","data":[..]}}],"source":".."}} ONLY with real numbers
   from the user, a file or a tool, ```compare, ```steps, ```timeline, ```cards, ```tree, ```math. Use one only when it helps.
{extra}"""

VERIFY_NUDGE = ("Before finishing: you changed files/projects but no real verification ran after the last change. "
                "Verify now with a tool (read the file back, run it or its tests, http_check/project_test). "
                "If verification is impossible, say clearly that the result is NOT verified.")

VERIFY_NUDGE_AR = ("قبل الإنهاء: عدّلت ملفات أو مشروعاً دون تحقق فعلي بعد آخر تعديل. تحقّق الآن بأداة "
                   "(اقرأ الملف، شغّل البرنامج أو اختباراته، http_check أو project_test). "
                   "إن تعذّر التحقق فاذكر صراحةً أن النتيجة غير متحقق منها.")


def is_arabic(text: str) -> bool:
    return bool(re.search(r"[؀-ۿ]", text or ""))


def system_prompt(app, extra_sections: list[str], learned: str | None = None) -> str:
    """learned: extra instructions of a version; None = those of the production version chosen in the Evolution lab."""
    if learned is None:
        try:
            learned = (app.settings.get("evolution.active", {}) or {}).get("prompt", {}).get("agent", "")
        except Exception:  # noqa: BLE001
            learned = ""
    extra = "\n".join(s for s in [*extra_sections, learned] if s)
    return SYSTEM.format(platform=app.platform, workspace=app.workspace, offline="ON" if app.offline else "off",
                         extra=("\n" + extra) if extra else "")


def report_text(report: dict, arabic: bool) -> str:
    """Factual footer generated from real tool outcomes (never from model claims)."""
    s = report["counts"]
    if arabic:
        ver = {True: "تم التحقق فعلياً ✅", False: "غير متحقق منه ⚠️"}[report["verified"]]
        lines = [f"— تقرير التنفيذ الفعلي: {s['total']} إجراء (نجح {s['ok']}، فشل {s['error']}، رُفض {s['denied']}، "
                 f"حُظر {s['blocked']}) — الحالة: {report['status']} — {ver}"]
    else:
        ver = {True: "verified ✅", False: "NOT verified ⚠️"}[report["verified"]]
        lines = [f"— Real execution report: {s['total']} actions (ok {s['ok']}, failed {s['error']}, denied {s['denied']}, "
                 f"blocked {s['blocked']}) — status: {report['status']} — {ver}"]
    for st in report["steps"][-12:]:
        mark = {"ok": "✔", "error": "✖", "denied": "⛔", "blocked": "⛔", "stopped": "■"}.get(st["status"], "•")
        lines.append(f"{mark} {st['summary'][:140]}")
    for ev in report["evidence"][-5:]:
        lines.append(("دليل: " if arabic else "evidence: ") + ev[:160])
    return "\n".join(lines)
