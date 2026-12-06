"""Offline, model-free understanding of common Arabic/English commands.

Used when no local model is available: "أنشئ ملف notes.txt فيه مرحبا" -> fs_write(...) through the normal
executor (same approvals, audit and undo). Only simple, unambiguous requests are handled; anything else returns
None so the caller can explain how to proceed.
"""
from __future__ import annotations

import re
import time
from dataclasses import dataclass, field
from pathlib import Path

_MAP = str.maketrans({"أ": "ا", "إ": "ا", "آ": "ا", "ٱ": "ا", "ى": "ي", "ة": "ه"})   # 1:1 -> spans stay aligned


def fold(text: str) -> str:
    return text.translate(_MAP).lower()


@dataclass
class Intent:
    tool: str
    args: dict                       # semantic keys: path, content, name, url, command, query, root, description
    label: str
    verify: tuple | None = None      # (tool, semantic args, expected text)
    extra: dict = field(default_factory=dict)


SYN = {
    "path": ["path", "file", "filepath", "file_path", "target", "dir", "directory", "folder", "dest"],
    "content": ["content", "text", "data", "body", "contents"],
    "command": ["command", "cmd", "script", "line"],
    "name": ["name", "app", "program", "application", "target", "path", "project"],
    "url": ["url", "link", "href", "target", "address"],
    "query": ["query", "pattern", "q", "text", "name", "glob", "term"],
    "root": ["root", "path", "dir", "directory", "folder", "cwd", "base"],
    "description": ["description", "prompt", "spec", "brief", "details", "goal"],
    "shell": ["shell"], "n": ["n", "count"], "id": ["id", "undo_id"], "names": ["names", "tools", "items"],
}


def fit_args(app, tool_name: str, semantic: dict) -> tuple[dict, str]:
    """Map semantic arguments onto the real parameter names of a registered tool."""
    tool = app.tools.get(tool_name)
    if tool is None:
        return {}, f"tool '{tool_name}' is not available on this system"
    props = tool.parameters.get("properties", {})
    out, used = {}, set()
    for key, val in semantic.items():
        if val is None:
            continue
        for cand in [key] + SYN.get(key, []):
            if cand in props and cand not in used:
                out[cand] = val
                used.add(cand)
                break
    missing = [r for r in tool.parameters.get("required", []) if r not in out]
    return out, (f"cannot map required argument(s) {missing} for {tool_name}" if missing else "")


def resolve(app, p: str) -> str:
    p = p.strip().strip("\"'«»“”`").rstrip(".,،")
    if not p:
        return str(app.workspace)
    q = Path(p).expanduser()
    return str(q if q.is_absolute() or re.match(r"^[A-Za-z]:[\\/]", p) else Path(app.workspace) / q)


_Q = r"[\"'«“`]"


def _clean(s: str) -> str:
    s = s.strip()
    if len(s) >= 2 and s[0] in "\"'«“`" and s[-1] in "\"'»”`":
        s = s[1:-1]
    return s.strip()


def _slug(text: str) -> str:
    s = re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:30]
    return s or "site-" + time.strftime("%H%M%S")


CREATE = r"(?:انشئ|انشي|انشا|اصنع|سوي|سو|اعمل|اكتب|جهز|ابغي|ابغى|ابي|اريد|بدي|create|make|write|generate|new)"
FOR_ME = r"(?:\s+(?:لي|لنا|me|a|an|the|new))*"
SEP = (r"(?:\s+(?:و?فيه|و?فيها|يحتوي(?:\s+علي)?|بمحتوي|محتواه|نصه|و?مكتوب\s+فيه|و?اكتب\s+فيه|بالنص|with\s+content|"
       r"with\s+the\s+text|with\s+text|containing|that\s+says|saying|with)\s*[:：]?\s*|\s*[:：]\s*)")
DESKTOP = r"(?:\s+(?:علي|في)\s+سطح\s+المكتب|\s+on\s+(?:the\s+|my\s+)?desktop)"


def parse(text: str, app) -> Intent | None:
    raw = (text or "").strip()
    f = fold(raw)

    def g(m, name):
        s, e = m.span(name)
        return raw[s:e] if s >= 0 else ""

    # --- build a website
    m = re.search(r"(?:ابن|ابني|انشئ|انشي|سوي|اعمل|اصنع|جهز|build|create|make)" + FOR_ME +
                  r"\s+(?:simple\s+)?(?:موقع(?:ا)?(?:\s+ويب)?|صفحه\s+ويب|web\s*site|site|web\s+page|landing\s+page)\s*(?P<d>.*)$", f)
    if m:
        desc = _clean(g(m, "d")) or raw
        return Intent("website_build", {"name": _slug(desc), "description": desc}, f"build website: {desc[:80]}")
    # --- create folder
    m = re.search(CREATE + FOR_ME + r"\s+(?:مجلد(?:ا)?|فولدر|دليل|folder|directory)\s+(?:باسم\s+|اسمه\s+|named\s+|called\s+)?"
                  r"(?P<n>" + _Q + r"[^\"'»”`]+[\"'»”`]|\S+)(?P<dk>" + DESKTOP + r")?", f)
    if m:
        name = _clean(g(m, "n"))
        base = Path.home() / "Desktop" if m.group("dk") else None
        path = str(base / name) if base else resolve(app, name)
        return Intent("fs_mkdir", {"path": path}, f"create folder {path}", ("fs_info", {"path": path}, None))
    # --- create file with optional content
    m = re.search(CREATE + FOR_ME + r"\s+(?:ملف(?:ا)?|الملف|(?:text\s+)?file)(?:\s+(?:نصي|text))?\s+"
                  r"(?:باسم\s+|اسمه\s+|named\s+|called\s+)?(?P<n>" + _Q + r"[^\"'»”`]+[\"'»”`]|[^\s:：]+)"
                  r"(?P<dk>" + DESKTOP + r")?(?:" + SEP + r"(?P<c>.+))?$", f, re.S)
    if m:
        name = _clean(g(m, "n"))
        if not re.search(r"\.\w{1,6}$", name):
            name += ".txt"
        content = _clean(g(m, "c")) if m.group("c") else ""
        content = content.replace("\\n", "\n")
        path = str(Path.home() / "Desktop" / name) if m.group("dk") else resolve(app, name)
        return Intent("fs_write", {"path": path, "content": content}, f"create file {path}",
                      ("fs_read", {"path": path}, content or None))
    # --- run a command
    m = re.search(r"^(?:نفذ|شغل|run|execute)\s+(?:لي\s+)?(?:the\s+)?(?:الامر|امر|command)\s*[:：]?\s*(?P<c>.+)$", f) or \
        re.search(r"^(?:run|execute|نفذ|شغل)\s+`(?P<c>[^`]+)`", f)
    if m:
        cmd = _clean(g(m, "c"))
        return Intent("run_command", {"command": cmd}, f"run: {cmd}")
    # --- open app / url / file
    m = re.search(r"^(?:افتح|افتحي|شغل|شغلي|open|launch|start)\s+(?:لي\s+)?(?:the\s+)?(?:برنامج\s+|تطبيق\s+|app\s+|program\s+|"
                  r"application\s+|الرابط\s+|رابط\s+|الموقع\s+|website\s+)?(?P<t>.+)$", f)
    if m:
        target = _clean(g(m, "t"))
        if re.match(r"^(https?://|www\.)|^[\w.-]+\.(com|net|org|io|dev|sa|ai|app)(/|$)", target, re.I):
            url = target if target.startswith("http") else "https://" + target
            return Intent("open_url", {"url": url}, f"open {url}")
        return Intent("app_launch", {"name": target}, f"open {target}")
    # --- list folder
    m = re.search(r"^(?:اعرض|اظهر|وريني|ورني|عرض|list|show)\s+(?:لي\s+)?(?:the\s+)?(?:محتويات|ملفات|محتوي|files|contents)"
                  r"(?:\s+(?:مجلد|المجلد|in|of|folder|directory))*\s*(?P<p>.*)$", f) or re.search(r"^ls\s*(?P<p>.*)$", f)
    if m:
        path = resolve(app, g(m, "p"))
        return Intent("fs_list", {"path": path}, f"list {path}")
    # --- read file
    m = re.search(r"^(?:اقرا|اعرض|اظهر|read|cat|display|show)\s+(?:لي\s+)?(?:the\s+)?(?:محتوي\s+)?(?:contents\s+of\s+)?"
                  r"(?:الملف|ملف|file)\s+(?P<p>.+)$", f)
    if m:
        path = resolve(app, g(m, "p"))
        return Intent("fs_read", {"path": path}, f"read {path}")
    # --- search files
    m = re.search(r"^(?:ابحث|دور|فتش|search|find|look)\s+(?:لي\s+)?(?:for\s+)?(?:عن\s+)?(?:ملفات|ملف|الملف|files?\s+)?\s*"
                  r"(?:named\s+)?(?P<q>.+?)(?:\s+(?:في|داخل|in)\s+(?P<r>.+))?$", f)
    if m:
        root = resolve(app, g(m, "r")) if m.group("r") else str(app.workspace)
        return Intent("fs_search", {"query": _clean(g(m, "q")), "root": root}, f"search {g(m, 'q')}")
    # --- delete (always asks for a separate approval)
    m = re.search(r"^(?:احذف|امسح|ازل|delete|remove)\s+(?:the\s+)?(?:الملف\s+|ملف\s+|المجلد\s+|مجلد\s+|file\s+|folder\s+)?(?P<p>.+)$", f)
    if m:
        path = resolve(app, g(m, "p"))
        return Intent("fs_delete", {"path": path}, f"delete {path}")
    return None


HELP_AR = ("لا يوجد نموذج ذكاء محلي متصل الآن، لكن يمكنك التحكم مباشرة بدون إنترنت:\n"
           "• عبارات مثل: «أنشئ ملف notes.txt فيه مرحبا»، «أنشئ مجلد مشاريع»، «افتح notepad»، "
           "«نفذ الأمر dir»، «اعرض محتويات المجلد .»، «اقرأ الملف notes.txt»، «ابحث عن ملف report»، «ابن موقع لمطعم».\n"
           "• أو أوامر مباشرة: /help لعرضها كلها.\n"
           "لتشغيل الفهم الكامل باللغة الطبيعية شغّل Ollama أو llama-server محلياً ثم اختر النموذج من الإعدادات.")
HELP_EN = ("No local model is connected, but you can still control the computer offline:\n"
           "• Phrases: 'create file notes.txt with hello', 'create folder projects', 'open notepad', "
           "'run command dir', 'list files in .', 'read file notes.txt', 'find files report', 'build a website for a bakery'.\n"
           "• Or direct commands: /help lists them.\n"
           "For full natural language, start Ollama or llama-server locally and pick the model in settings.")
