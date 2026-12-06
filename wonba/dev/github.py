"""GitHub integration: search, clone (git CLI in the live terminal, dulwich fallback), ZIP download, project analysis."""
from __future__ import annotations

import json
import os
import re
import shutil
import time
from collections import Counter
from pathlib import Path
from urllib.parse import quote, urlparse

from ..agent.tools import Tool
from ..core.risk import Assessment, assess_path
from .toolchain import open_url, safe_extract

API = "https://api.github.com"
SKIP_DIRS = {".git", "node_modules", ".venv", "venv", "__pycache__", "dist", "build", ".next", ".cache", "target",
             ".idea", ".vscode", "vendor", ".tox", ".mypy_cache", ".pytest_cache", "coverage"}
LANG = {".py": "Python", ".js": "JavaScript", ".mjs": "JavaScript", ".cjs": "JavaScript", ".ts": "TypeScript",
        ".tsx": "TypeScript", ".jsx": "JavaScript", ".html": "HTML", ".css": "CSS", ".scss": "CSS", ".vue": "Vue",
        ".svelte": "Svelte", ".rs": "Rust", ".go": "Go", ".java": "Java", ".kt": "Kotlin", ".cs": "C#", ".cpp": "C++",
        ".cc": "C++", ".c": "C", ".h": "C/C++", ".rb": "Ruby", ".php": "PHP", ".swift": "Swift", ".m": "Objective-C",
        ".sh": "Shell", ".ps1": "PowerShell", ".md": "Markdown", ".json": "JSON", ".yml": "YAML", ".yaml": "YAML"}
FRAMEWORKS = {"react": "React", "vue": "Vue", "svelte": "Svelte", "next": "Next.js", "nuxt": "Nuxt", "vite": "Vite",
              "express": "Express", "@angular/core": "Angular", "astro": "Astro", "electron": "Electron",
              "tailwindcss": "Tailwind", "flask": "Flask", "django": "Django", "fastapi": "FastAPI",
              "streamlit": "Streamlit", "gradio": "Gradio", "pytest": "pytest", "jest": "Jest", "vitest": "Vitest"}


def normalize_repo_url(repo: str) -> str:
    repo = repo.strip()
    if re.fullmatch(r"[\w.-]+/[\w.-]+", repo):
        return f"https://github.com/{repo}.git"
    u = urlparse(repo)
    if u.scheme in ("https", "http") or repo.startswith("git@"):
        return repo
    raise ValueError(f"unsupported repository URL: {repo} (use https://... or owner/name)")


def repo_name(repo: str) -> str:
    base = re.sub(r"\.git$", "", repo.rstrip("/").split("/")[-1].split(":")[-1])
    return re.sub(r"[^\w.-]", "_", base) or "repo"


class GitHub:
    def __init__(self, app):
        self.app = app

    # ------------------------------------------------------------------ search
    def search(self, query: str, limit: int = 10, sort: str = "stars") -> dict:
        if self.app.offline:
            return {"ok": False, "error": "offline mode: GitHub search is disabled"}
        url = f"{API}/search/repositories?q={quote(query)}&sort={sort}&order=desc&per_page={max(1, min(limit, 50))}"
        try:
            with open_url(url, headers={"Accept": "application/vnd.github+json"}, timeout=30) as r:
                data = json.loads(r.read())
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "error": f"GitHub search failed: {e}"}
        items = [{"full_name": i["full_name"], "url": i["html_url"], "clone_url": i["clone_url"],
                  "description": (i.get("description") or "")[:300], "stars": i.get("stargazers_count", 0),
                  "language": i.get("language"), "license": (i.get("license") or {}).get("spdx_id"),
                  "updated": i.get("updated_at"), "default_branch": i.get("default_branch")}
                 for i in data.get("items", [])[:limit]]
        return {"ok": True, "query": query, "total": data.get("total_count", 0), "items": items}

    # ------------------------------------------------------------------ clone
    def _dest(self, name: str, dest) -> Path:
        return Path(dest).expanduser().resolve() if dest else Path(self.app.workspace) / "repos" / name

    def clone(self, url: str, dest=None, depth: int = 1, task_id: str = "", branch: str | None = None,
              preapproved: bool = False) -> dict:
        try:
            src = normalize_repo_url(url)
        except ValueError as e:
            return {"ok": False, "error": str(e)}
        target = self._dest(repo_name(src), dest)
        if target.exists() and any(target.iterdir()):
            return {"ok": False, "error": f"destination exists and is not empty: {target}"}
        if self.app.offline:
            return {"ok": False, "error": "offline mode: cloning is disabled"}
        if not preapproved:
            a = Assessment({"download"}, [f"clone {src}"]).merge(
                assess_path(str(target), "write", str(self.app.workspace), str(self.app.data_dir)))
            try:
                self.app.guard("github_clone", a, f"git clone {src} -> {target}", {"url": src, "dest": str(target)}, task_id)
            except PermissionError as e:
                return {"ok": False, "error": str(e), "denied": True}
        target.parent.mkdir(parents=True, exist_ok=True)
        term = getattr(self.app, "terminal", None)
        if shutil.which("git") and term is not None:
            br = f" --branch {branch}" if branch else ""
            dp = f" --depth {int(depth)}" if depth else ""
            r = term.run(f'git clone{dp}{br} --progress "{src}" "{target}"', task_id=task_id, title="git clone",
                         timeout=3600, preapproved=True)
            ok = r.get("exit_code") == 0 and (target / ".git").exists()
            res = {"ok": ok, "method": "git", "path": str(target), "exit_code": r.get("exit_code"),
                   "command_id": r.get("command_id"), "output": (r.get("output") or "")[-1500:]}
            if ok:
                h = term.run(f'git -C "{target}" rev-parse HEAD', task_id=task_id, title="git rev-parse", timeout=60)
                res["head"] = (h.get("output") or "").strip().splitlines()[-1:] or None
        else:
            res = self._clone_dulwich(src, target, depth, task_id)
        if res["ok"]:
            res["files"] = sum(1 for _ in self._walk(target))
            self.app.audit.record("repo_cloned", url=src, path=str(target), method=res["method"])
        else:
            res.setdefault("error", "clone failed")
        return res

    def _clone_dulwich(self, src, target: Path, depth, task_id) -> dict:
        try:
            from dulwich import porcelain
        except ImportError:
            return {"ok": False, "method": "none", "error": "neither git nor dulwich is available"}
        events = self.app.events

        class _Err:
            def write(self, b):
                txt = b.decode("utf-8", "replace") if isinstance(b, bytes) else str(b)
                if txt.strip():
                    events.emit("git_progress", task_id=task_id, text=txt[-300:])
                return len(b)

            def flush(self):
                pass
        try:
            repo = porcelain.clone(src, str(target), depth=depth or None, errstream=_Err(), checkout=True)
            head = repo.head().decode()
            repo.close()
            return {"ok": True, "method": "dulwich", "path": str(target), "head": head}
        except Exception as e:  # noqa: BLE001
            return {"ok": False, "method": "dulwich", "error": f"{type(e).__name__}: {e}"}

    # ------------------------------------------------------------------ zip
    def download_zip(self, repo_or_url: str, ref: str | None = None, dest=None, task_id: str = "",
                     preapproved: bool = False, max_bytes: int = 1 << 30, max_files: int = 100_000) -> dict:
        s = repo_or_url.strip()
        if re.fullmatch(r"[\w.-]+/[\w.-]+", s):
            urls = [f"https://github.com/{s}/archive/refs/heads/{b}.zip" for b in ([ref] if ref else ["main", "master"])]
            name = repo_name(s)
        elif urlparse(s).scheme in ("http", "https"):
            urls, name = [s], re.sub(r"\.zip$", "", repo_name(urlparse(s).path)) or "download"
        else:
            return {"ok": False, "error": "give owner/repo or an http(s) URL to a .zip"}
        target = self._dest(name, dest)
        if target.exists() and any(target.iterdir()):
            return {"ok": False, "error": f"destination exists and is not empty: {target}"}
        if not preapproved:
            a = Assessment({"download"}, [f"download {urls[0]}"]).merge(
                assess_path(str(target), "write", str(self.app.workspace), str(self.app.data_dir)))
            try:
                self.app.guard("github_download_zip", a, f"Download {urls[0]} and extract to {target}",
                               {"urls": urls, "dest": str(target)}, task_id)
            except PermissionError as e:
                return {"ok": False, "error": str(e), "denied": True}
        tc = getattr(self.app, "toolchain", None)
        if tc is None:
            return {"ok": False, "error": "toolchain module unavailable"}
        tmp = Path(self.app.data_dir) / "downloads" / f"{name}-{int(time.time())}.zip"
        last = {}
        for u in urls:
            last = tc.download(u, tmp, preapproved=True, task_id=task_id, max_bytes=max_bytes)
            if last.get("ok"):
                break
        if not last.get("ok"):
            return {"ok": False, "error": last.get("error", "download failed"), "tried": urls}
        try:
            ex = safe_extract(tmp, target, max_bytes=max_bytes, max_files=max_files, strip_top=True)
        except Exception as e:  # noqa: BLE001
            shutil.rmtree(target, ignore_errors=True)
            return {"ok": False, "error": f"rejected archive: {e}"}
        finally:
            tmp.unlink(missing_ok=True)
        self.app.audit.record("zip_extracted", source=last.get("path"), dest=str(target), files=ex["files"])
        self.app.events.emit("file_changed", path=str(target), action="extracted", task_id=task_id, files=ex["files"])
        return {"ok": True, "path": str(target), "files": ex["files"], "bytes": ex["bytes"], "sha256": last.get("sha256"),
                "analysis": self.analyze(target)}

    # ------------------------------------------------------------------ analyze
    def _walk(self, root: Path, limit: int = 50_000):
        n = 0
        for dirpath, dirnames, filenames in os.walk(root):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for f in filenames:
                n += 1
                if n > limit:
                    return
                yield Path(dirpath) / f

    def analyze(self, path) -> dict:
        root = Path(path).expanduser().resolve()
        if not root.is_dir():
            return {"ok": False, "error": f"not a folder: {root}"}
        files = list(self._walk(root))
        rel = {p.relative_to(root).as_posix() for p in files}
        langs = Counter(LANG[p.suffix.lower()] for p in files if p.suffix.lower() in LANG)
        res = {"ok": True, "path": str(root), "files": len(files), "languages": dict(langs.most_common(8)),
               "types": [], "frameworks": [], "manifests": [], "dependencies": {}, "scripts": {},
               "entry_points": [], "commands": {}, "package_manager": None}

        def rd(name, n=200_000):
            try:
                return (root / name).read_text(encoding="utf-8", errors="replace")[:n]
            except OSError:
                return ""
        deps_seen = set()
        if "package.json" in rel:
            res["types"].append("node")
            res["manifests"].append("package.json")
            try:
                pkg = json.loads(rd("package.json"))
            except ValueError:
                pkg = {}
            deps = {**pkg.get("dependencies", {}), **pkg.get("devDependencies", {})}
            res["dependencies"]["npm"] = {"dependencies": pkg.get("dependencies", {}),
                                          "devDependencies": pkg.get("devDependencies", {})}
            deps_seen |= set(deps)
            scripts = pkg.get("scripts", {}) or {}
            res["scripts"] = scripts
            pm = ("pnpm" if "pnpm-lock.yaml" in rel else "yarn" if "yarn.lock" in rel else
                  "bun" if ("bun.lockb" in rel or "bun.lock" in rel) else "npm")
            res["package_manager"] = pm
            run = "npm run" if pm == "npm" else pm
            c = {"install": {"npm": "npm ci" if "package-lock.json" in rel else "npm install",
                             "pnpm": "pnpm install", "yarn": "yarn install", "bun": "bun install"}[pm] + (" --no-audit --no-fund" if pm == "npm" else "")}
            if "dev" in scripts:
                c["run"] = f"{run} dev"
            elif "start" in scripts:
                c["run"] = f"{pm} start" if pm != "npm" else "npm start"
            elif pkg.get("main"):
                c["run"] = f"node {pkg['main']}"
            t = scripts.get("test", "")
            if t and "no test specified" not in t:
                c["test"] = f"{pm} test" if pm != "npm" else "npm test"
            if "build" in scripts:
                c["build"] = f"{run} build"
            res["commands"] = c
            for k in ("main", "module", "bin"):
                if pkg.get(k):
                    res["entry_points"].append(f"{k}: {pkg[k] if isinstance(pkg[k], str) else json.dumps(pkg[k])}")
            if pkg.get("engines"):
                res["engines"] = pkg["engines"]
        py_deps = []
        for req in sorted(r for r in rel if re.fullmatch(r"requirements[\w.-]*\.txt", r)):
            res["manifests"].append(req)
            py_deps += [ln.strip() for ln in rd(req).splitlines() if ln.strip() and not ln.startswith(("#", "-"))]
        if "pyproject.toml" in rel:
            res["manifests"].append("pyproject.toml")
            text = rd("pyproject.toml")
            try:
                import tomllib
                data = tomllib.loads(text)
                py_deps += list(data.get("project", {}).get("dependencies", []) or [])
                py_deps += [k for k in (data.get("tool", {}).get("poetry", {}).get("dependencies", {}) or {}) if k != "python"]
                if data.get("project", {}).get("scripts"):
                    res["entry_points"] += [f"script: {k}" for k in data["project"]["scripts"]]
            except Exception:
                py_deps += re.findall(r'^\s*"([A-Za-z0-9_.-]+)', text, re.M)
        for m in ("setup.py", "setup.cfg", "Pipfile", "environment.yml"):
            if m in rel:
                res["manifests"].append(m)
        if py_deps or any(r.endswith(".py") for r in rel):
            res["types"].append("python")
            names = {re.split(r"[<>=!~\[; ]", d.strip())[0].lower() for d in py_deps if d.strip()}
            deps_seen |= names
            res["dependencies"]["python"] = sorted(names)
            c = res["commands"] if "node" not in res["types"] else res.setdefault("python_commands", {})
            if any(r.startswith("requirements") for r in res["manifests"]):
                c.setdefault("install", "python -m pip install -r requirements.txt")
            elif "pyproject.toml" in rel:
                c.setdefault("install", "python -m pip install -e .")
            for entry, cmd in (("manage.py", "python manage.py runserver"), ("app.py", "python app.py"),
                               ("main.py", "python main.py"), ("run.py", "python run.py")):
                if entry in rel:
                    res["entry_points"].append(entry)
                    c.setdefault("run", cmd)
                    break
            if "pytest" in names or any(re.search(r"(^|/)test_[^/]+\.py$", r) for r in rel):
                c.setdefault("test", "python -m pytest -q" if "pytest" in names else "python -m unittest discover -v")
        if "index.html" in rel and "node" not in res["types"]:
            res["types"].append("static-site")
            res["commands"].setdefault("run", "python -m http.server 8000 --bind 127.0.0.1")
        for marker, kind, cmds in (("Cargo.toml", "rust", {"build": "cargo build", "run": "cargo run", "test": "cargo test"}),
                                   ("go.mod", "go", {"build": "go build ./...", "run": "go run .", "test": "go test ./..."}),
                                   ("pom.xml", "java", {"build": "mvn package", "test": "mvn test"}),
                                   ("build.gradle", "java", {"build": "gradle build", "test": "gradle test"}),
                                   ("Gemfile", "ruby", {"install": "bundle install"}),
                                   ("composer.json", "php", {"install": "composer install"}),
                                   ("Dockerfile", "docker", {}), ("docker-compose.yml", "docker", {"run": "docker compose up"})):
            if marker in rel:
                res["manifests"].append(marker)
                if kind not in res["types"]:
                    res["types"].append(kind)
                for k, v in cmds.items():
                    res["commands"].setdefault(k, v)
        if any(r.endswith((".csproj", ".sln")) for r in rel):
            res["types"].append("dotnet")
            for k, v in {"build": "dotnet build", "run": "dotnet run", "test": "dotnet test"}.items():
                res["commands"].setdefault(k, v)
        res["frameworks"] = sorted({v for k, v in FRAMEWORKS.items() if k in deps_seen})
        res["tree"] = sorted(
            [{"name": p.name + ("/" if p.is_dir() else ""), "size": p.stat().st_size if p.is_file() else None}
             for p in root.iterdir() if p.name not in SKIP_DIRS], key=lambda x: x["name"])[:60]
        readme = next((r for r in rel if re.fullmatch(r"readme(\.\w+)?", r, re.I)), None)
        if readme:
            res["readme"] = re.sub(r"\s+", " ", rd(readme, 3000))[:400]
        lic = next((r for r in rel if re.fullmatch(r"(licen[cs]e|copying)(\.\w+)?", r, re.I)), None)
        if lic:
            res["license"] = next((ln.strip() for ln in rd(lic, 2000).splitlines() if ln.strip()), "")[:120]
        if not res["types"]:
            res["types"].append("unknown")
        return res

    # ------------------------------------------------------------------ tools
    def register_tools(self, registry):
        ws, dd = lambda: str(self.app.workspace), lambda: str(self.app.data_dir)

        def clone_assess(a, c):
            tgt = self._dest(repo_name(a.get("url", "repo")), a.get("dest"))
            return Assessment({"download"}, [f"clone {a.get('url')}"]).merge(assess_path(str(tgt), "write", ws(), dd()))

        registry.register(Tool(
            "github_search", "Search public GitHub repositories (name, stars, language, license).",
            {"type": "object", "properties": {"query": {"type": "string"}, "limit": {"type": "integer"}}, "required": ["query"]},
            lambda a, c: self.search(a["query"], a.get("limit", 10)), categories=("network",), group="dev",
            network=True, summary=lambda a: f"Search GitHub: {a.get('query')}"))
        registry.register(Tool(
            "github_clone", "Clone a git repository (https URL or owner/name) into the workspace with git (shown live).",
            {"type": "object", "properties": {"url": {"type": "string"}, "dest": {"type": "string"},
                                              "depth": {"type": "integer"}, "branch": {"type": "string"}}, "required": ["url"]},
            lambda a, c: self.clone(a["url"], a.get("dest"), a.get("depth", 1), c.task_id, a.get("branch"), preapproved=True),
            assess=clone_assess, group="dev", network=True, summary=lambda a: f"git clone {a.get('url')}"))
        registry.register(Tool(
            "github_download_zip", "Download a repository or .zip URL and extract it safely into the workspace.",
            {"type": "object", "properties": {"repo_or_url": {"type": "string"}, "ref": {"type": "string"},
                                              "dest": {"type": "string"}}, "required": ["repo_or_url"]},
            lambda a, c: self.download_zip(a["repo_or_url"], a.get("ref"), a.get("dest"), c.task_id, preapproved=True),
            categories=("download", "write"), group="dev", network=True,
            summary=lambda a: f"Download ZIP {a.get('repo_or_url')}"))
        registry.register(Tool(
            "project_analyze", "Read a project's structure: languages, manifests, dependencies, scripts, and the "
                               "install/run/test commands.",
            {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]},
            lambda a, c: self.analyze(a["path"]), categories=("read",), group="dev",
            summary=lambda a: f"Analyze project {a.get('path')}"))
