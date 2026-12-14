"""Capabilities and categories: how a task, a user's goals and a skill are put in the same terms.

A capability is something WONBA may need for a task (for example "internal communications" or "authentication").
Each one has Arabic and English trigger words (matched on folded text), GitHub search words, and a tree category.
Nothing here is a skill: a capability is covered only when an ACTIVE skill matches it (see growth.py, tree.py).
"""
from __future__ import annotations

import re

from ..agent.intents import fold

# category id -> Arabic label shown in the tree (order = default order of the tree)
CATEGORIES = {
    "frontend": "تطوير الواجهات",
    "backend": "تطوير الخوادم وواجهات API",
    "data": "قواعد البيانات والبيانات",
    "testing": "الاختبار والجودة",
    "ai": "هندسة الذكاء الاصطناعي",
    "process": "أساليب العمل الهندسي",
    "documents": "المستندات والملفات",
    "writing": "الكتابة والتواصل",
    "design": "التصميم",
    "automation": "الأتمتة والأدوات",
    "other": "مهارات أخرى",
}

# (id, Arabic title, category, triggers (Arabic + English), GitHub search words)
_CAPS = [
    ("frontend-ui", "واجهات الويب", "frontend",
     ["واجهه", "واجهات", "صفحه هبوط", "موقع", "react", "frontend", "front end", "landing page", "css", "ui design", "next.js", "nextjs"],
     ["frontend", "ui", "react"]),
    ("accessibility", "إتاحة الوصول", "frontend", ["اتاحه الوصول", "accessibility", "a11y", "wcag"], ["accessibility", "wcag"]),
    ("authentication", "تسجيل الدخول والمصادقة", "backend",
     ["تسجيل الدخول", "مصادقه", "حسابات المستخدمين", "authentication", "auth", "login", "oauth", "jwt", "sign in"],
     ["authentication", "auth", "login"]),
    ("payments", "الاشتراكات والدفع", "backend",
     ["اشتراكات", "اشتراك شهري", "الدفع", "مدفوعات", "subscription", "subscriptions", "payments", "stripe", "billing", "checkout"],
     ["stripe", "subscriptions", "billing"]),
    ("api-backend", "الخوادم وواجهات API", "backend",
     ["خادم", "واجهه برمجيه", "backend", "rest api", "fastapi", "express", "node.js server", "api server"],
     ["backend", "api", "server"]),
    ("admin-dashboard", "لوحات الإدارة", "frontend",
     ["لوحه تحكم", "لوحه اداره", "لوحه الاداره", "admin dashboard", "admin panel", "dashboard"],
     ["admin", "dashboard"]),
    ("database", "تصميم قواعد البيانات", "data",
     ["قاعده بيانات", "قواعد البيانات", "database", "sqlite", "postgres", "postgresql", "sql schema"],
     ["database", "sql", "postgres"]),
    ("data-analysis", "تحليل البيانات", "data",
     ["تحليل البيانات", "حلل البيانات", "data analysis", "csv", "رسم بياني", "chart"], ["data", "analysis"]),
    ("testing", "الاختبارات", "testing",
     ["اختبار الموقع", "اختبارات", "unit test", "e2e", "playwright", "integration test", "test suite"], ["testing", "playwright"]),
    ("ai-integration", "دمج نماذج الذكاء الاصطناعي", "ai",
     ["مساعد ذكي", "ذكاء اصطناعي", "ai assistant", "llm", "chatbot", "rag", "ai agent", "mcp server"],
     ["llm", "agent", "mcp"]),
    ("documents-office", "ملفات المكتب", "documents",
     ["وورد", "بوربوينت", "عرض تقديمي", "pdf", "بي دي اف", "docx", "pptx", "xlsx", "excel", "اكسل"],
     ["docx", "pdf", "pptx"]),
    ("internal-comms", "المراسلات الداخلية والتقارير", "writing",
     ["تقرير حاله", "تقرير اسبوعي", "تقرير الحاله", "تحديث للاداره", "تحديث الاداره", "نشره داخليه", "نشره الشركه",
      "مراسلات داخليه", "3p", "status report", "leadership update", "internal comms", "internal communications",
      "company newsletter", "project update", "incident report"],
     ["internal communications", "status report", "newsletter"]),
    ("doc-coauthoring", "كتابة الوثائق بالمشاركة", "writing",
     ["وثيقه تقنيه", "مستند تصميم", "اكتب مواصفات", "technical spec", "design doc", "proposal", "rfc", "documentation"],
     ["documentation", "spec", "writing"]),
    ("visual-design", "التصميم المرئي", "design",
     ["تصميم", "شعار", "بوستر", "هويه بصريه", "design", "poster", "logo", "brand", "canvas", "theme"],
     ["design", "brand", "theme"]),
    ("automation", "أتمتة المتصفح والأدوات", "automation",
     ["المتصفح", "اتمته", "scrape", "browser automation", "workflow automation", "github actions", "ci/cd"],
     ["automation", "browser", "ci"]),
]


class Capability(dict):
    """{id, title, category, triggers, search}; a dict so it serializes as is."""


CAPABILITIES = [Capability(id=i, title=t, category=c, triggers=tr, search=s) for i, t, c, tr, s in _CAPS]
BY_ID = {c["id"]: c for c in CAPABILITIES}

# category rules for skills: words in a skill's name/title/description/triggers -> category (first match wins)
_CATEGORY_RULES = [
    ("testing", r"\b(test|testing|tdd|e2e|playwright|qa|quality|debug|debugging)\b|اختبار"),
    ("ai", r"\b(llm|mcp|agent|agents|rag|prompt|model|ai|context engineering)\b|ذكاء"),
    ("frontend", r"\b(frontend|front-end|ui|ux|css|react|web ?app|website|webapp|browser testing|accessibility)\b|واجه|موقع"),
    ("backend", r"\b(backend|api|server|auth|authentication|stripe|payments?|security|hardening|observability|performance|"
                r"full-?stack)\b|خادم"),
    ("data", r"\b(database|sql|sqlite|postgres|data|csv|analytics|spreadsheet)\b|بيانات"),
    ("documents", r"\b(docx|pdf|pptx|xlsx|excel|word|powerpoint|office|document files?)\b|مستند|اكسل|وورد"),
    ("process", r"\b(planning|git|review|refactor|simplification|incremental|shipping|launch|deprecation|migration|idea|interview|"
                r"workflow|constraint|doubt|source-driven|spec-driven|task breakdown)\b"),
    ("writing", r"\b(comms|communications?|newsletter|report|writing|docs|documentation|adr|spec|coauthor)\b|كتاب|تقرير"),
    ("design", r"\b(design|brand|theme|art|canvas|gif|visual|blender|3d)\b|تصميم"),
    ("automation", r"\b(automation|automate|windows|desktop|ci|cd|github)\b|اتمت"),
]


def _hit(folded: str, trig: str) -> bool:
    t = fold(trig)
    if not t:
        return False
    if t.isascii():
        return re.search(r"(?<![a-z0-9])" + re.escape(t) + r"(?![a-z0-9])", folded) is not None
    return t in folded


def match(text: str) -> list[Capability]:
    """Capabilities a task text needs (by trigger words, folded Arabic/English)."""
    g = fold(text or "")
    return [c for c in CAPABILITIES if any(_hit(g, t) for t in c["triggers"])]


def category_of(meta: dict) -> str:
    """Tree category of a skill: its declared category, else the first rule that matches its words."""
    cat = str(meta.get("category") or "")
    if cat in CATEGORIES:
        return cat
    for cap in BY_ID.values():                    # a skill made for a capability sits in its category
        if meta.get("capability") == cap["id"]:
            return cap["category"]
    head = " ".join([str(meta.get("name") or "").replace("-", " "), str(meta.get("title") or "")]).lower()
    body = str(meta.get("description") or "")[:300].lower()
    for text in (head, body):                     # its name and title decide first, then its description
        for cid, rx in _CATEGORY_RULES:
            if re.search(rx, text):
                return cid
    return "other"


# a user's working context (profile role or goals) -> capabilities that matter to it
_ROLE_RULES = [
    (r"dev|program|engineer|coder|software|مطور|مبرمج|برمج|مهندس برمجيات", ["frontend-ui", "api-backend", "authentication", "database",
                                                                         "testing", "ai-integration"]),
    (r"design|مصمم|تصميم", ["visual-design", "frontend-ui", "accessibility"]),
    (r"writ|content|author|كاتب|كتابه|محتوي", ["internal-comms", "doc-coauthoring", "documents-office"]),
    (r"data|analyst|بيانات|محلل", ["data-analysis", "database", "documents-office"]),
    (r"business|manager|founder|اعمال|مدير|اداره|رائد", ["internal-comms", "documents-office", "data-analysis"]),
    (r"student|research|طالب|باحث|بحث", ["doc-coauthoring", "documents-office", "data-analysis"]),
]


def for_goals(goals: list[str]) -> list[Capability]:
    """Capabilities implied by the user's goals: roles from the profile and the words of the current task."""
    out: list = []
    for g in goals or []:
        fg = fold(str(g))
        for rx, ids in _ROLE_RULES:
            if re.search(rx, fg):
                out += [BY_ID[i] for i in ids]
        out += match(str(g))
    seen, uniq = set(), []
    for c in out:
        if c["id"] not in seen:
            seen.add(c["id"])
            uniq.append(c)
    return uniq


def profile_goals() -> tuple[list[str], str]:
    """The user's goals from the profile engine when it exists (wonba.memory.profile.get_profile), else nothing.
    Returns (goals, source) where source is 'profile' or ''."""
    try:
        from ..memory import profile as _p          # added by the conversation system; absent on older builds
    except Exception:  # noqa: BLE001
        return [], ""
    try:
        prof = _p.get_profile() or {}
    except Exception:  # noqa: BLE001
        return [], ""
    goals: list[str] = []
    for key in ("role", "context", "active_context", "title"):
        v = prof.get(key) if isinstance(prof, dict) else None
        if isinstance(v, str) and v.strip():
            goals.append(v)
    for key in ("contexts", "domains", "goals", "interests"):
        v = prof.get(key) if isinstance(prof, dict) else None
        if isinstance(v, dict):
            goals += [str(k) for k, s in sorted(v.items(), key=lambda kv: -float(kv[1] or 0)
                                                if isinstance(kv[1], (int, float)) else 0)[:4]]
        elif isinstance(v, list):
            goals += [str(x.get("id") or x.get("name") or x) if isinstance(x, dict) else str(x) for x in v[:6]]
    return goals, ("profile" if goals else "")
