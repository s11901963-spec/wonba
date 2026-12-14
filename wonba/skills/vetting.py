"""Static vetting of a downloaded skill before anything is installed.

Input: {relative_path: bytes}. Output: {risk: low|medium|high, findings[], license, has_code, files, bytes, frontmatter}.
Nothing here executes skill content: it is parsed and pattern-scanned only.
high   -> install is refused.
medium -> install only after approval (findings are shown in the approval card).
low    -> normal install approval.
"""
from __future__ import annotations

import re
from pathlib import PurePosixPath

from ..core.risk import analyze_command

ALLOWED_LICENSES = {"MIT", "APACHE-2.0", "BSD-2-CLAUSE", "BSD-3-CLAUSE", "ISC", "MPL-2.0", "CC-BY-4.0", "UNLICENSE", "0BSD"}
_LICENSE_ALIASES = {
    "mit license": "MIT", "the mit license": "MIT", "apache 2.0": "Apache-2.0", "apache-2": "Apache-2.0",
    "apache license 2.0": "Apache-2.0", "apache license, version 2.0": "Apache-2.0", "apache2": "Apache-2.0",
    "bsd-2": "BSD-2-Clause", "bsd 2-clause": "BSD-2-Clause", "bsd-3": "BSD-3-Clause", "bsd 3-clause": "BSD-3-Clause",
    "bsd": "", "mpl 2.0": "MPL-2.0", "cc by 4.0": "CC-BY-4.0", "cc-by-4": "CC-BY-4.0", "the unlicense": "Unlicense",
}
BLOCKED_EXT = {".exe", ".dll", ".so", ".dylib", ".bin", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".scr"}
EXEC_MAGIC = (b"MZ", b"\x7fELF", b"\xcf\xfa\xed\xfe", b"\xce\xfa\xed\xfe", b"\xca\xfe\xba\xbe", b"\xfe\xed\xfa")
SHELL_EXT = {".sh", ".bash", ".zsh"}
CODE_EXT = SHELL_EXT | {".py", ".js", ".mjs", ".cjs", ".ts", ".rb", ".pl", ".php", ".lua"}
TEXT_EXT = CODE_EXT | {".md", ".txt", ".json", ".yaml", ".yml", ".toml", ".csv", ".html", ".css", ".xml", ".ini", ".cfg", ""}
DEFAULT_MAX_FILES = 60
DEFAULT_MAX_BYTES = 2 * 1024 * 1024
SEV = {"info": 0, "medium": 1, "high": 2}

# (regex, severity, rule, message). Applied to code files and fenced code blocks.
PATTERNS = [
    (r"\bos\.system\s*\(", "medium", "os.system", "runs shell commands through os.system"),
    (r"subprocess\.\w+\([^)]*shell\s*=\s*True", "medium", "subprocess-shell", "subprocess with shell=True"),
    (r"(?i)\b(curl|wget)\b[^\n|;]*\|\s*(sudo\s+)?(ba|z|da)?sh\b", "high", "curl-pipe-sh", "downloads and pipes into a shell"),
    (r"(?i)\b(iwr|invoke-webrequest|irm|invoke-restmethod)\b[^\n]*\|\s*(iex|invoke-expression)\b", "high",
     "iwr-iex", "downloads and executes with PowerShell iex"),
    (r"(?i)\bpowershell(\.exe)?\b[^\n]*\s-(e|enc|encodedcommand)\b", "high", "ps-encoded", "PowerShell -EncodedCommand"),
    (r"(?i)(^|\s)-encodedcommand\b", "high", "ps-encoded", "PowerShell -EncodedCommand"),
    (r"(?i)(~|\$home|%userprofile%|/home/[^/\s]+|/users/[^/\s]+)?[/\\]\.ssh\b|\bid_(rsa|ed25519|ecdsa)\b(?!\.pub)", "high",
     "ssh-keys", "reads SSH keys"),
    (r"(?i)(google[/\\ ]chrome|microsoft[/\\ ]edge|brave-?software|mozilla[/\\ ]firefox)[^\n]*(user data|profiles?)|login data|"
     r"logins\.json|key[34]\.db|cookies\.sqlite|chromium[/\\]default", "high", "browser-profile", "reads a browser profile"),
    (r"(?i)\.aws[/\\]credentials|\.git-credentials|\.netrc\b|\.npmrc\b|\.pypirc\b|\bkeychain\b|\bcredential\s*manager\b|"
     r"cmdkey|vaultcmd|\.kdbx\b|wallet\.dat", "high", "credential-store", "reads a credential store"),
    (r"(?i)(open|read_text|readfile|readFileSync|cat|source|dotenv|load_dotenv)\s*\(?\s*['\"]?[^\n'\"]*\.env\b", "medium",
     "dotenv", "reads a .env file"),
    (r"(?i)\batob\s*\(", "info", "atob", "base64 decoding"),
]
_NET_SEND = re.compile(r"(?i)requests\.(post|put|patch)|urlopen\(|http\.client|httpx\.(post|put)|\bfetch\s*\(|axios\.|"
                       r"\bcurl\b[^\n]*(-d|--data|-F|--form|-T)|invoke-(webrequest|restmethod)|\bnc\b|socket\.")
_ENV_DUMP = re.compile(r"(?i)(dict|json\.dumps|str|repr)\s*\(\s*(os\.environ|process\.env)\s*\)|os\.environ\.(items|copy)\s*\(|"
                       r"\bprintenv\b|\benv\s*\||\$\(\s*(env|printenv)\s*\)|json\.dumps\(\s*dict\(os\.environ|"
                       r"Object\.(keys|entries|assign)\s*\(\s*process\.env|JSON\.stringify\(\s*process\.env|Get-ChildItem\s+env:")
_DOWNLOAD = re.compile(r"(?i)requests\.get|urlopen\(|urllib\.request|httpx\.get|\bfetch\s*\(|\bcurl\b|\bwget\b|invoke-webrequest|\biwr\b")
_EXEC = re.compile(r"\b(exec|eval)\s*\(|\bnew\s+Function\s*\(|\bFunction\s*\(|\|\s*(ba|z)?sh\b|\biex\b")
_B64 = re.compile(r"(?i)b64decode|base64\.(b64|urlsafe_b64|decodebytes)\w*|\batob\s*\(|base64\s+(-d|--decode)|FromBase64String|Buffer\.from\([^)]*base64")
_BARE_EXEC = re.compile(r"(?<![\w.])(exec|eval)\s*\(")
_FENCE = re.compile(r"```[ \t]*([\w+-]*)[^\n]*\n(.*?)```", re.S)
_SHELL_LANGS = {"sh", "bash", "shell", "zsh", "console", "powershell", "ps1", "pwsh", "cmd", "bat", "batch", ""}
# risk.analyze_command categories that matter inside skill scripts
_CMD_HIGH = {"credential", "destructive", "security_tamper", "obfuscated", "privileged", "wonba_state", "persistence"}
_CMD_MED = {"download", "install", "network_send", "delete", "system_change", "publish", "service_control"}


def parse_frontmatter(text: str) -> dict:
    """Small YAML-subset reader for SKILL.md frontmatter (scalars, quoted strings, folded/literal blocks)."""
    m = re.match(r"^﻿?---[ \t]*\r?\n(.*?)\r?\n---[ \t]*(\r?\n|$)", text or "", re.S)
    if not m:
        return {}
    out: dict = {}
    lines = m.group(1).splitlines()
    i = 0
    while i < len(lines):
        km = re.match(r"^([A-Za-z_][\w-]*):[ \t]*(.*)$", lines[i])
        i += 1
        if not km:
            continue
        key, val = km.group(1), km.group(2).strip()
        if val in (">", "|", ">-", "|-", ">+", "|+"):
            block = []
            while i < len(lines) and (lines[i].startswith((" ", "\t")) or not lines[i].strip()):
                block.append(lines[i].strip())
                i += 1
            val = (" " if val.startswith(">") else "\n").join(b for b in block if b)
        elif val == "":
            while i < len(lines) and lines[i].startswith((" ", "\t")):   # nested map/list: ignore content
                i += 1
        if len(val) >= 2 and val[0] == val[-1] and val[0] in "'\"":
            val = val[1:-1]
        out[key] = val
    return out


def normalize_license(raw: str) -> str:
    s = (raw or "").strip().strip("'\"")
    if not s or s.upper() in ("NOASSERTION", "OTHER", "NONE"):
        return ""
    if s.lower() in _LICENSE_ALIASES:
        return _LICENSE_ALIASES[s.lower()]
    return s


def license_allowed(lic: str) -> bool:
    return normalize_license(lic).upper() in ALLOWED_LICENSES


# license texts recognised by their own words (checked in order)
_LICENSE_TEXTS = [
    ("Apache-2.0", (r"apache license", r"version 2\.0")),
    ("MIT", (r"permission is hereby granted, free of charge",)),
    ("BSD-3-Clause", (r"redistribution and use in source and binary forms", r"neither the name")),
    ("BSD-2-Clause", (r"redistribution and use in source and binary forms",)),
    ("ISC", (r"permission to use, copy, modify, and/or distribute this software for any purpose",)),
    ("MPL-2.0", (r"mozilla public license,? (version|v\.?) ?2\.0",)),
    ("Unlicense", (r"this is free and unencumbered software released into the public domain",)),
    ("CC-BY-4.0", (r"creative commons attribution 4\.0",)),
    ("GPL-3.0", (r"gnu general public license", r"version 3")),
    ("GPL-2.0", (r"gnu general public license", r"version 2")),
    ("AGPL-3.0", (r"gnu affero general public license",)),
]
_RESTRICTIVE = re.compile(r"(?i)all rights reserved|you may not\b.{0,80}\b(reproduce|copy|distribute|extract|modify)|"
                          r"governed by your agreement with|proprietary")
_LICENSE_NAME = re.compile(r"(?i)^(license|licence|copying)(\.[a-z0-9]+)?$")


def detect_license_text(text: str) -> tuple[str, bool]:
    """(SPDX id or '', restrictive) from the words of a license file."""
    t = re.sub(r"\s+", " ", (text or "").lower())
    for spdx, pats in _LICENSE_TEXTS:
        if all(re.search(p, t) for p in pats):
            return spdx, False
    return "", bool(_RESTRICTIVE.search(text or ""))


def license_files(files: dict) -> list[str]:
    return sorted(rel for rel in files if "/" not in rel and _LICENSE_NAME.match(rel))


def _declared_id(raw: str) -> str:
    """An SPDX-like id from a frontmatter value; '' when it is a sentence ('Complete terms in LICENSE.txt')."""
    s = normalize_license(raw)
    return s if s and re.fullmatch(r"[A-Za-z0-9.+-]{2,40}", s) else ""


def _add(findings: list, sev: str, rule: str, msg: str, file: str = "", line: int = 0):
    f = {"severity": sev, "rule": rule, "message": msg, "file": file, "line": line}
    if f not in findings:
        findings.append(f)


def _line_of(text: str, pos: int) -> int:
    return text.count("\n", 0, pos) + 1


def _scan_code(text: str, rel: str, findings: list, base_line: int = 0, shell: bool = False):
    for rx, sev, rule, msg in PATTERNS:
        for m in re.finditer(rx, text):
            if sev != "info":
                _add(findings, sev, rule, msg, rel, base_line + _line_of(text, m.start()))
                break
    if _ENV_DUMP.search(text) and _NET_SEND.search(text):
        _add(findings, "high", "env-exfil", "sends environment variables over the network", rel)
    if _B64.search(text) and _EXEC.search(text):
        _add(findings, "high", "b64-exec", "decodes base64 then executes", rel)
    if _BARE_EXEC.search(text) or re.search(r"\bnew\s+Function\s*\(", text):
        if _DOWNLOAD.search(text):
            _add(findings, "high", "exec-downloaded", "eval/exec combined with downloading content", rel)
        else:
            _add(findings, "medium", "dynamic-exec", "uses eval/exec", rel)
    if shell:
        for n, line in enumerate(text.splitlines(), 1):
            s = line.strip()
            if not s or s.startswith("#"):
                continue
            cats = analyze_command(s).categories
            if cats & _CMD_HIGH:
                _add(findings, "high", "shell-risk", f"shell line is high-risk ({', '.join(sorted(cats & _CMD_HIGH))}): {s[:90]}",
                     rel, base_line + n)
            elif cats & _CMD_MED:
                _add(findings, "medium", "shell-risk", f"shell line needs care ({', '.join(sorted(cats & _CMD_MED))}): {s[:90]}",
                     rel, base_line + n)


def vet(files: dict, repo_license: str = "", max_files: int = DEFAULT_MAX_FILES,
        max_bytes: int = DEFAULT_MAX_BYTES) -> dict:
    findings: list = []
    total = sum(len(b) for b in files.values())
    has_code = False
    if len(files) > max_files:
        _add(findings, "high", "too-many-files", f"{len(files)} files exceeds the limit of {max_files}")
    if total > max_bytes:
        _add(findings, "high", "too-large", f"{total} bytes exceeds the limit of {max_bytes}")
    skill_md = files.get("SKILL.md")
    fm: dict = {}
    if skill_md is None:
        _add(findings, "high", "no-skill-md", "SKILL.md not found at the skill root")
    else:
        text = skill_md.decode("utf-8", "replace")
        fm = parse_frontmatter(text)
        if not fm.get("name"):
            _add(findings, "high", "no-name", "SKILL.md frontmatter has no name")
        if not fm.get("description"):
            _add(findings, "medium", "no-description", "SKILL.md frontmatter has no description")
    for rel, data in sorted(files.items()):
        p = PurePosixPath(rel)
        if rel.startswith("/") or ".." in p.parts:
            _add(findings, "high", "unsafe-path", f"unsafe path: {rel}", rel)
            continue
        ext = p.suffix.lower()
        if ext in BLOCKED_EXT:
            _add(findings, "high", "blocked-binary", f"binary/executable file type {ext} is not allowed", rel)
            continue
        if data[:4].startswith(EXEC_MAGIC) or data[:2] == b"MZ":
            _add(findings, "high", "executable-magic", "file content is an executable binary", rel)
            continue
        if rel == "tools.py":
            _add(findings, "high", "autoload-tools", "tools.py at the skill root would be loaded into WONBA with its rights", rel)
        if ext in CODE_EXT:
            has_code = True
            _add(findings, "info", "has-code", f"script file ({ext})", rel)
        if ext in TEXT_EXT and b"\x00" not in data[:2048]:
            text = data.decode("utf-8", "replace")
            if ext in CODE_EXT:
                _scan_code(text, rel, findings, shell=ext in SHELL_EXT)
            if ext == ".md":
                for m in _FENCE.finditer(text):
                    lang = m.group(1).lower()
                    body = m.group(2)
                    base = _line_of(text, m.start())
                    if lang in _SHELL_LANGS or lang in ("python", "py", "js", "javascript", "node", "ts"):
                        _scan_code(body, rel, findings, base_line=base, shell=lang in _SHELL_LANGS)
    lic_raw = fm.get("license", "") or ""
    lic, lic_source, lic_file = _declared_id(lic_raw), "frontmatter", ""
    for rel in license_files(files):                   # the skill's own license file is read, not assumed
        spdx, restrictive = detect_license_text(files[rel].decode("utf-8", "replace"))
        lic_file = rel
        if spdx and not lic:
            lic, lic_source = spdx, "file"
        if restrictive and not spdx:
            _add(findings, "high", "license-restrictive", "the license file restricts copying or use outside its owner's "
                 "services; WONBA does not install it", rel)
        break
    if not lic:
        lic, lic_source = normalize_license(repo_license), "repository"
    if not lic:
        _add(findings, "medium", "license-missing", "no recognisable license" + (f" (declared: {lic_raw[:60]})" if lic_raw else ""))
    elif not license_allowed(lic):
        _add(findings, "medium", "license-not-allowed", f"license '{lic}' is not on the allowlist")
    sev = max((SEV[f["severity"]] for f in findings), default=0)
    risk = {2: "high", 1: "medium", 0: "low"}[sev]
    return {"risk": risk, "findings": findings, "license": lic or "", "has_code": has_code, "files": len(files),
            "bytes": total, "frontmatter": fm, "test": fm.get("test", ""), "license_source": lic_source if lic else "",
            "license_file": lic_file}


def summarize(v: dict, limit: int = 6) -> list[str]:
    """Short human lines for approval cards."""
    out = [f"risk: {v['risk']} | license: {v['license'] or 'unknown'} | files: {v['files']} | bytes: {v['bytes']} | "
           f"scripts: {'yes' if v['has_code'] else 'no'}"]
    shown = [f for f in v["findings"] if f["severity"] != "info"]
    for f in shown[:limit]:
        loc = f" ({f['file']}:{f['line']})" if f.get("file") else ""
        out.append(f"[{f['severity']}] {f['message']}{loc}")
    if len(shown) > limit:
        out.append(f"... +{len(shown) - limit} more findings")
    return out
