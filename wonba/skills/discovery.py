"""Skill discovery sources: GitHub (unauthenticated by default) and a generic JSON index.

Base URLs come from settings (`skills_engine.*`) so tests can point them at a local stub:
  github_api   https://api.github.com            repository search, repo info, commits, git trees
  github_raw   https://raw.githubusercontent.com raw file download
  curated_repos ["anthropics/skills"]
  index_url / index_enabled   generic JSON index returning [{name, description, repo, path}] (disabled by default)
An optional token is read from the GITHUB_TOKEN environment variable at request time and never stored.
With a token, search looks for files named SKILL.md (code search) besides repository search. When the REST API refuses
a repository request (rate limit, policy), trees, commits and files are read over git instead (gitsource.py).
"""
from __future__ import annotations

import json
import math
import os
import re
import time
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime, timezone

from .gitsource import GitError, GitSource
from .vetting import parse_frontmatter

DEFAULTS = {
    "github_api": "https://api.github.com",
    "github_raw": "https://raw.githubusercontent.com",
    "curated_repos": ["anthropics/skills"],
    "index_url": "",
    "index_enabled": False,       # skills.sh: no public JSON endpoint could be confirmed, so it is shipped disabled
    "max_repos": 6,
    "max_skills_per_repo": 40,
    "timeout": 20,
    "max_file_bytes": 1024 * 1024,
    "code_search": "auto",        # auto: use GitHub code search (files named SKILL.md) when GITHUB_TOKEN is set; on / off
    "git_fallback": True,         # read trees and files over git when the REST API refuses or rate-limits a repository
    "git_base": "https://github.com",
    "max_code_hits": 10,
}
STOP = {"a", "an", "the", "to", "for", "of", "in", "on", "and", "or", "with", "my", "me", "i", "make", "build", "create",
        "app", "please", "need", "want", "that", "this", "is", "it", "how", "do", "can", "using", "use", "from"}
SEARCH_TERMS = ("SKILL.md", "agent-skills")


class SourceError(Exception):
    pass


def tokens(text: str) -> list[str]:
    return [t for t in re.findall(r"[\w]+", (text or "").lower()) if len(t) > 1]


def keywords(text: str) -> list[str]:
    return list(dict.fromkeys(t for t in tokens(text) if t not in STOP))


def jaccard(a: str, b: str) -> float:
    sa, sb = {t for t in tokens(a) if t not in STOP}, {t for t in tokens(b) if t not in STOP}
    return len(sa & sb) / len(sa | sb) if sa and sb else 0.0


def _age_days(iso: str) -> float | None:
    try:
        dt = datetime.fromisoformat((iso or "").replace("Z", "+00:00"))
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=timezone.utc)
        return max(0.0, (datetime.now(timezone.utc) - dt).total_seconds() / 86400)
    except ValueError:
        return None


class Discovery:
    def __init__(self, app):
        self.app = app
        self.errors: list[str] = []
        self.transport: dict[str, str] = {}      # repo -> "rest" | "git": how its files were last read
        self._git: GitSource | None = None

    def git(self) -> GitSource | None:
        """The git transport, or None when it is turned off or git is not installed."""
        if not self.cfg("git_fallback") or not GitSource.available():
            return None
        if self._git is None or self._git.base != str(self.cfg("git_base")).rstrip("/"):
            self._git = GitSource(str(self.cfg("git_base")), timeout=max(60.0, float(self.cfg("timeout")) * 3))
        return self._git

    def _via_git(self, what: str, err: Exception, fn):
        g = self.git()
        if g is None or self.app.offline:
            raise err
        try:
            return fn(g)
        except GitError as e:
            raise SourceError(f"{err}; git also failed for {what}: {e}") from e

    # ---- configuration
    def cfg(self, key: str):
        return self.app.settings.get(f"skills_engine.{key}", DEFAULTS[key])

    def _check_online(self):
        if self.app.offline:
            raise SourceError("offline mode: network sources are disabled")

    # ---- HTTP
    def _open(self, url: str, accept: str = "") -> bytes:
        self._check_online()
        headers = {"User-Agent": "wonba-skills-engine", "Accept": accept or "application/vnd.github+json"}
        token = os.environ.get("GITHUB_TOKEN", "").strip()
        if token:
            headers["Authorization"] = f"Bearer {token}"
        req = urllib.request.Request(url, headers=headers)
        try:
            with urllib.request.urlopen(req, timeout=float(self.cfg("timeout"))) as r:
                data = r.read(int(self.cfg("max_file_bytes")) + 1)
        except urllib.error.HTTPError as e:
            if e.code in (403, 429):
                raise SourceError(f"rate limited or forbidden by {urllib.parse.urlparse(url).netloc} (HTTP {e.code}); "
                                  "set GITHUB_TOKEN in the environment for a higher limit") from e
            raise SourceError(f"HTTP {e.code} for {url}") from e
        except (urllib.error.URLError, TimeoutError, OSError) as e:
            raise SourceError(f"cannot reach {urllib.parse.urlparse(url).netloc or url}: {e}") from e
        if len(data) > int(self.cfg("max_file_bytes")):
            raise SourceError(f"response too large: {url}")
        return data

    def _json(self, url: str):
        try:
            return json.loads(self._open(url).decode("utf-8"))
        except ValueError as e:
            raise SourceError(f"invalid JSON from {url}") from e

    def _api(self, path: str) -> str:
        return self.cfg("github_api").rstrip("/") + path

    # ---- GitHub primitives
    def search_repos(self, query: str, per_page: int = 8) -> list[dict]:
        q = urllib.parse.urlencode({"q": query, "sort": "stars", "order": "desc", "per_page": per_page})
        return (self._json(self._api(f"/search/repositories?{q}")) or {}).get("items", [])

    def repo_info(self, repo: str) -> dict:
        try:
            d = self._json(self._api(f"/repos/{repo}"))
        except SourceError as e:            # refused (rate limit, policy): the search API carries the same fields
            found = self.repos_by_search([repo])
            if repo.lower() not in found:
                raise SourceError(f"{e}; repository search did not find {repo} either") from e
            return found[repo.lower()]
        return self.info_from_search({**d, "full_name": d.get("full_name") or repo})

    @staticmethod
    def info_from_search(item: dict) -> dict:
        lic = item.get("license") or {}
        return {"repo": item.get("full_name", ""), "default_branch": item.get("default_branch") or "main",
                "stars": int(item.get("stargazers_count") or 0), "license": lic.get("spdx_id") or "",
                "updated_at": item.get("pushed_at") or item.get("updated_at") or "", "description": item.get("description") or "",
                "archived": bool(item.get("archived")), "fork": bool(item.get("fork")), "size_kb": int(item.get("size") or 0),
                "open_issues": int(item.get("open_issues_count") or 0), "topics": list(item.get("topics") or [])[:10]}

    def repos_by_search(self, repos: list[str]) -> dict:
        """Metadata of several repositories with one repository search (repo:a/b repo:c/d)."""
        out = {}
        for i in range(0, len(repos), 6):
            chunk = [r for r in repos[i:i + 6] if re.fullmatch(r"[\w.-]+/[\w.-]+", r)]
            if not chunk:
                continue
            q = urllib.parse.urlencode({"q": " ".join(f"repo:{r}" for r in chunk), "per_page": len(chunk)})
            for it in (self._json(self._api(f"/search/repositories?{q}")) or {}).get("items", []):
                info = self.info_from_search(it)
                out[info["repo"].lower()] = info
        return out

    def commit_sha(self, repo: str, ref: str) -> str:
        try:
            d = self._json(self._api(f"/repos/{repo}/commits/{urllib.parse.quote(ref, safe='')}"))
        except SourceError as e:
            return self._via_git(f"{repo}@{ref}", e, lambda g: g.ls_remote(repo, ref))
        sha = d.get("sha", "") if isinstance(d, dict) else ""
        if not re.fullmatch(r"[0-9a-fA-F]{7,64}", sha or ""):
            raise SourceError(f"no commit sha for {repo}@{ref}")
        return sha

    def tree(self, repo: str, ref: str) -> list[dict]:
        try:
            d = self._json(self._api(f"/repos/{repo}/git/trees/{urllib.parse.quote(ref, safe='')}?recursive=1"))
        except SourceError as e:
            entries = self._via_git(f"{repo}@{ref}", e, lambda g: g.tree(repo, ref)[0])
            self.transport[repo] = "git"
            return entries
        self.transport[repo] = "rest"
        return [e for e in d.get("tree", []) if e.get("type") == "blob"]

    def skill_dirs(self, repo: str, ref: str) -> list[str]:
        """Every directory holding a SKILL.md ('' = repo root)."""
        out = []
        for e in self.tree(repo, ref):
            p = e.get("path", "")
            if p == "SKILL.md" or p.endswith("/SKILL.md"):
                out.append(p[: -len("SKILL.md")].rstrip("/"))
        return sorted(out)

    def raw(self, repo: str, ref: str, path: str) -> bytes:
        if self.transport.get(repo) == "git" and self._git is not None:
            try:
                return self._git.read(repo, ref, path)
            except GitError:
                pass
        url = f"{self.cfg('github_raw').rstrip('/')}/{repo}/{urllib.parse.quote(ref, safe='')}/{urllib.parse.quote(path)}"
        try:
            return self._open(url, accept="*/*")
        except SourceError as e:
            return self._via_git(f"{repo}:{path}", e, lambda g: g.read(repo, ref, path))

    def raw_url(self, repo: str, ref: str, path: str) -> str:
        return f"{self.cfg('github_raw').rstrip('/')}/{repo}/{ref}/{path}"

    def fetch_skill(self, repo: str, path: str, ref: str = "") -> dict:
        """Download every file of one skill folder at an exact commit. Returns files + provenance."""
        path = path.strip("/")
        if path.endswith("SKILL.md"):
            path = path[: -len("SKILL.md")].rstrip("/")
        info = self.repo_info(repo)
        ref = ref or info["default_branch"]
        sha = self.commit_sha(repo, ref)
        prefix = path + "/" if path else ""
        entries = [e for e in self.tree(repo, sha) if e["path"].startswith(prefix) and e["path"][len(prefix):]]
        if not any(e["path"] == prefix + "SKILL.md" for e in entries):
            raise SourceError(f"no SKILL.md in {repo}:{path or '/'}")
        max_files = int(self.app.settings.get("skills_engine.max_files", 60))
        max_bytes = int(self.app.settings.get("skills_engine.max_bytes", 2 * 1024 * 1024))
        total = sum(int(e.get("size") or 0) for e in entries)
        files: dict[str, bytes] = {}
        oversize = len(entries) > max_files or total > max_bytes
        if not oversize:        # never download what vetting will refuse anyway
            for e in entries:
                files[e["path"][len(prefix):]] = self.raw(repo, sha, e["path"])
        return {"repo": repo, "path": path, "ref": ref, "commit_sha": sha, "files": files, "info": info,
                "url": f"https://github.com/{repo}/tree/{sha}/{path}".rstrip("/"),
                "oversize": oversize, "entries": len(entries), "entry_bytes": total,
                "transport": self.transport.get(repo, "rest"), "file_sizes": {e["path"][len(prefix):]: int(e.get("size") or 0) for e in entries}}

    # ---- generic JSON index
    def index_candidates(self) -> list[dict]:
        if not self.cfg("index_enabled") or not self.cfg("index_url"):
            return []
        data = json.loads(self._open(self.cfg("index_url"), accept="application/json").decode("utf-8"))
        if isinstance(data, dict):
            data = data.get("skills") or data.get("items") or []
        out = []
        for it in data if isinstance(data, list) else []:
            if isinstance(it, dict) and it.get("repo") and it.get("name"):
                out.append({"name": str(it["name"]), "description": str(it.get("description") or ""), "source": "index",
                            "repo": str(it["repo"]), "path": str(it.get("path") or "").strip("/"), "url": str(it.get("url") or ""),
                            "stars": int(it.get("stars") or 0), "license": str(it.get("license") or ""),
                            "updated_at": str(it.get("updated_at") or "")})
        return out

    # ---- search
    def _repo_candidates(self, info: dict, kws: list[str], source: str, cache: dict) -> list[dict]:
        repo = info["repo"]
        ref = info["default_branch"]
        dirs = self.skill_dirs(repo, ref)
        limit = int(self.cfg("max_skills_per_repo"))
        if len(dirs) > limit:     # prefer folders whose path mentions a keyword
            dirs.sort(key=lambda d: -sum(k in d.lower() for k in kws))
            dirs = dirs[:limit]
        out = []
        for d in dirs:
            md_path = (d + "/" if d else "") + "SKILL.md"
            key = (repo, md_path)
            if key not in cache:
                try:
                    cache[key] = parse_frontmatter(self.raw(repo, ref, md_path).decode("utf-8", "replace"))
                except SourceError as e:
                    self.errors.append(f"{repo}:{md_path}: {e}")
                    continue
            fm = cache[key]
            name = fm.get("name") or (d.split("/")[-1] if d else repo.split("/")[-1])
            out.append({"name": name, "description": fm.get("description", ""), "source": source, "repo": repo, "path": d,
                        "url": f"https://github.com/{repo}/tree/{ref}/{d}".rstrip("/"),
                        "stars": info["stars"], "license": fm.get("license") or info["license"],
                        "updated_at": info["updated_at"]})
        return out

    # ---- file search (GitHub code search: needs a token)
    def use_code_search(self) -> bool:
        mode = str(self.cfg("code_search")).lower()
        return mode == "on" or (mode == "auto" and bool(os.environ.get("GITHUB_TOKEN", "").strip()))

    def code_search(self, words: list[str], per_page: int = 20) -> list[dict]:
        """Files named SKILL.md whose text matches the words: [{repo, path (folder), commit, fork}]."""
        q = urllib.parse.urlencode({"q": ("filename:SKILL.md " + " ".join(words)).strip(), "per_page": per_page})
        out = []
        for it in (self._json(self._api(f"/search/code?{q}")) or {}).get("items", []):
            path = str(it.get("path") or "")
            if path.rsplit("/", 1)[-1] != "SKILL.md":
                continue
            rep = it.get("repository") or {}
            m = re.search(r"/blob/([0-9a-f]{40})/", str(it.get("html_url") or ""))
            out.append({"repo": str(rep.get("full_name") or ""), "path": path[: -len("SKILL.md")].rstrip("/"),
                        "commit": m.group(1) if m else "", "fork": bool(rep.get("fork"))})
        return out

    def _code_candidates(self, kws: list[str], extra: list[str], cache: dict) -> list[dict]:
        hits, seen = [], set()
        phrases = [kws[:3]] + [keywords(x)[:3] for x in extra]
        for words in phrases:
            if not words:
                continue
            try:
                found = self.code_search(words)
            except SourceError as e:
                self.errors.append(f"code search '{' '.join(words)}': {e}")
                continue
            for h in found:
                k = (h["repo"].lower(), h["path"])
                if h["repo"] and k not in seen:
                    seen.add(k)
                    hits.append(h)
        hits = hits[: int(self.cfg("max_code_hits"))]
        infos = {}
        try:
            infos = self.repos_by_search(sorted({h["repo"] for h in hits}))
        except SourceError as e:
            self.errors.append(f"repository details: {e}")
        out = []
        for h in hits:
            info = infos.get(h["repo"].lower()) or {"stars": 0, "license": "", "updated_at": "", "archived": False, "default_branch": "main"}
            md_path = (h["path"] + "/" if h["path"] else "") + "SKILL.md"
            ref = h["commit"] or info.get("default_branch") or "main"
            try:
                fm = cache.setdefault((h["repo"], md_path), parse_frontmatter(self.raw(h["repo"], ref, md_path).decode("utf-8", "replace")))
            except SourceError as e:
                self.errors.append(f"{h['repo']}:{md_path}: {e}")
                continue
            name = fm.get("name") or (h["path"].split("/")[-1] if h["path"] else h["repo"].split("/")[-1])
            out.append({"name": name, "description": fm.get("description", ""), "source": "github-code", "repo": h["repo"],
                        "path": h["path"], "url": f"https://github.com/{h['repo']}/tree/{ref}/{h['path']}".rstrip("/"),
                        "commit": h["commit"], "stars": int(info.get("stars") or 0), "license": fm.get("license") or info.get("license", ""),
                        "updated_at": info.get("updated_at", ""), "archived": bool(info.get("archived")), "fork": h["fork"],
                        "content_match": True})
        return out

    def search(self, query: str, installed: list[dict] | None = None, limit: int = 10, extra_queries: list[str] | None = None) -> list[dict]:
        """Ranked candidates {name, description, source, repo, path, url, stars, license, updated_at, duplicate_of}.
        With a token: files named SKILL.md found by code search first; repository search + git trees fill the rest."""
        self.errors = []
        kws = keywords(query)
        cache: dict = {}
        cands: list[dict] = []
        infos: dict[str, tuple[dict, str]] = {}
        if self.use_code_search() and not self.app.offline:
            cands += self._code_candidates(kws, list(extra_queries or []), cache)
        for repo in self.cfg("curated_repos"):
            try:
                infos[repo] = (self.repo_info(repo), "github-curated")
            except SourceError as e:
                self.errors.append(f"{repo}: {e}")
        base = " ".join(kws[:4])
        queries = [f"{base} {t}".strip() for t in SEARCH_TERMS] + list(extra_queries or [])
        if len(cands) >= limit:              # code search already found enough real files
            queries = []
        found = 0
        for q in queries:
            try:
                items = self.search_repos(q)
            except SourceError as e:
                self.errors.append(f"search '{q}': {e}")
                if self.app.offline:
                    break
                continue
            for it in items:
                name = it.get("full_name", "")
                if name and name not in infos and found < int(self.cfg("max_repos")):
                    infos[name] = (self.info_from_search(it), "github")
                    found += 1
        for repo, (info, source) in infos.items():
            try:
                cands += self._repo_candidates(info, kws, source, cache)
            except SourceError as e:
                self.errors.append(f"{repo}: {e}")
        try:
            cands += self.index_candidates()
        except (SourceError, ValueError) as e:
            self.errors.append(f"index: {e}")
        seen, uniq = set(), []
        for c in cands:
            k = (c["repo"].lower(), c["path"])
            if k not in seen:
                seen.add(k)
                uniq.append(c)
        for c in uniq:
            c["score"] = self.score(c, kws)
            c["duplicate_of"] = self.duplicate_of(c, installed or [])
        uniq.sort(key=lambda c: -c["score"])
        if kws:   # drop candidates that match nothing at all
            uniq = [c for c in uniq if c["score"] >= 0.5] or uniq[:0]
        return uniq[:limit]

    @staticmethod
    def score(c: dict, kws: list[str]) -> float:
        name, desc, path = c["name"].lower(), (c.get("description") or "").lower(), (c.get("path") or "").lower()
        kw = 0.0
        for k in kws:
            if k in name or k in path:
                kw += 2.0
            elif k in desc:
                kw += 1.0
        kw = kw / max(1, len(kws)) if kws else 1.0
        if c.get("content_match"):          # GitHub matched the words inside the file itself
            kw = max(kw, 0.5)
        stars = math.log10(int(c.get("stars") or 0) + 1) / 4          # 10k stars ~ 1.0
        age = _age_days(c.get("updated_at", ""))
        recency = 0.0 if age is None else max(0.0, 1 - age / 730)       # linear over two years
        quality = (-1.5 if c.get("archived") else 0.0) + (-0.3 if c.get("fork") else 0.0)
        return round(kw * 3 + min(stars, 1.0) + recency + quality, 4) if kw else 0.0

    @staticmethod
    def duplicate_of(c: dict, installed: list[dict]) -> str:
        for s in installed:
            if s["name"].lower() == c["name"].lower():
                return s["name"]
        for s in installed:
            if c.get("description") and jaccard(c["description"], s.get("description", "")) >= 0.6:
                return s["name"]
        return ""


def now() -> float:
    return time.time()
