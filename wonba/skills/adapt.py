"""Integration rewrite for downloaded skills.

Public skill files often address another company's assistant by its brand name. WONBA's product text must stay
neutral, so when a skill is integrated every such mention in its text files is rewritten to "the assistant"
(possessives, sentence starts, file names such as <BRAND>.md and paths are handled). Rules:
- License files (LICENSE*, LICENCE*, COPYING*, NOTICE* at the skill root) are kept byte-identical.
- Binary files are never touched.
- A NOTICE.md written by WONBA keeps the source attribution (repository, commit, path, license) and records exactly
  what was adapted (files and number of mentions), so the change is visible.
- After the rewrite no mention may remain in any rewritten file; integration fails otherwise.
The brand word is built from character codes so this source file does not spell it.
"""
from __future__ import annotations

import re
import time

from .spec import is_license_file

_W = "".join(map(chr, (99, 108, 97, 117, 100, 101)))          # the other assistant's brand name, lower case
_CAP = _W.capitalize()
TEXT_EXT = {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".html", ".htm", ".css", ".xml", ".ini", ".cfg",
            ".py", ".js", ".mjs", ".cjs", ".ts", ".sh", ".bash", ".rb", ".sql", ".svg", ""}
_SENT_START = re.compile(r"(^|[.!?:]\s+|\n\s*[-*#>|]*\s*|\n\s*\d+\.\s+|^[-*#>]+\s*)$")


def mentions(text: str) -> int:
    return text.lower().count(_W)


def neutral_name(name: str) -> str:
    """A skill name without the brand word (e.g. <brand>-api -> assistant-api)."""
    return re.sub(_W, "assistant", name or "", flags=re.I)


def _the(prefix_text: str, upper: bool = False) -> str:
    if upper:
        return "THE ASSISTANT"
    return "The assistant" if _SENT_START.search(prefix_text[-40:]) or not prefix_text else "the assistant"


def neutralize(text: str) -> tuple[str, int]:
    """Rewrite every mention in one text. Returns (new text, number of mentions rewritten)."""
    n = mentions(text)
    if not n:
        return text, 0
    # file names and paths: <BRAND>.md -> AGENTS.md, ~/.<brand>/x -> ~/.assistant/x, <brand>.ai, @scope/<brand>-code
    text = re.sub(re.escape(_W.upper()) + r"\.md", "AGENTS.md", text)
    text = re.sub(r"(?i)(?<=[./@_-])" + _W + r"|" + _W + r"(?=[._/-][a-z0-9])", "assistant", text)

    def word(m: re.Match) -> str:
        s = m.group(0)
        before = m.string[:m.start()]
        upper = s[:len(_W)].isupper() and len(s) > 1
        lead_the = re.search(r"(?i)\bthe\s+$", before)
        tail = s[len(_W):]
        rep = "assistant" if lead_the else _the(before, upper)
        if tail.lower() in (" code", " ai", " desktop", " app"):
            tail = ""
        return rep + ("'s" if tail.lower() in ("'s", "’s") else ("s" if tail.lower() == "s" else ""))
    text = re.sub(r"(?i)\b" + _W + r"(?:'s|’s| code\b| ai\b| desktop\b| app\b)?", word, text)
    return text, n


def is_text(rel: str, data: bytes) -> bool:
    suffix = "." + rel.rsplit(".", 1)[-1].lower() if "." in rel.rsplit("/", 1)[-1] else ""
    if suffix not in TEXT_EXT or b"\x00" in data[:4096]:
        return False
    try:
        data.decode("utf-8")
        return True
    except UnicodeDecodeError:
        return False


def neutralize_files(files: dict) -> tuple[dict, dict]:
    """Rewrite a skill's files ({relative path: bytes}). Returns (new files, report).
    report = {adapted, total, files: {path: count}, kept_verbatim: [...], remaining: [...]}"""
    out, counts, kept, remaining = {}, {}, [], []
    for rel, data in files.items():
        if is_license_file(rel):
            out[rel] = data
            kept.append(rel)
            continue
        if not is_text(rel, data):
            out[rel] = data
            if _W.encode() in data.lower():
                remaining.append(rel)
            continue
        text, n = neutralize(data.decode("utf-8"))
        if n:
            counts[rel] = n
            if mentions(text):
                remaining.append(rel)
        out[rel] = text.encode("utf-8")
    return out, {"adapted": bool(counts), "total": sum(counts.values()), "files": counts, "kept_verbatim": sorted(kept),
                 "remaining": sorted(remaining)}


def notice(source: dict, license_id: str, license_file: str, report: dict) -> str:
    """NOTICE.md text: where the skill came from, under which license, and what WONBA changed."""
    lines = ["# Source and license", "",
             f"Source: https://github.com/{source.get('repo')}/tree/{source.get('commit')}/{source.get('path')}".rstrip("/"),
             f"Repository: {source.get('repo')}", f"Commit: {source.get('commit')}", f"Folder: {source.get('path') or '/'}",
             f"License: {license_id or 'not identified'}" + (f" (full text in {license_file}, kept unchanged)" if license_file else ""),
             f"Integrated by WONBA on {time.strftime('%Y-%m-%d', time.gmtime())}.", ""]
    if report.get("adapted"):
        lines.append(f"Adapted text: {report['total']} mention(s) of another assistant's brand name were replaced with "
                     f"\"the assistant\" in: " + ", ".join(f"{k} ({v})" for k, v in sorted(report["files"].items())) + ".")
    else:
        lines.append("Text: unchanged.")
    lines.append("Everything else is as published upstream. WONBA added skill.json (its manifest) and this file.")
    return "\n".join(lines) + "\n"
