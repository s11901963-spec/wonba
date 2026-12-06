"""Toolchain detection and installation from official sources.

Windows: winget (installers come from the vendors' official URLs and are hash-checked by winget), or the vendor's
official installer/archive (Node: SHASUMS256.txt; signed .exe: Authenticode check), or a local installer file the
user already has (offline). Linux/macOS: user-level Node archive; system packages need the user's own sudo/brew.
Every install/download asks for approval and runs visibly through the live terminal.
"""
from __future__ import annotations

import hashlib
import json
import os
import platform as _pf
import re
import shutil
import subprocess
import tarfile
import time
import urllib.request
import zipfile
from pathlib import Path
from urllib.parse import urlparse

from ..agent.tools import Tool
from ..core.risk import Assessment

TOOLS = {
    "python": {"cmds": ["python3", "python", "py"], "version": ["--version"], "winget": "Python.Python.3.12"},
    "node": {"cmds": ["node"], "version": ["--version"], "winget": "OpenJS.NodeJS.LTS"},
    "npm": {"cmds": ["npm"], "version": ["--version"], "winget": "OpenJS.NodeJS.LTS"},
    "git": {"cmds": ["git"], "version": ["--version"], "winget": "Git.Git"},
    "pwsh": {"cmds": ["pwsh"], "version": ["--version"], "winget": "Microsoft.PowerShell"},
    "winget": {"cmds": ["winget"], "version": ["--version"], "winget": None},
    "code": {"cmds": ["code"], "version": ["--version"], "winget": "Microsoft.VisualStudioCode"},
    "blender": {"cmds": ["blender"], "version": ["--version"], "winget": "BlenderFoundation.Blender"},
    "dotnet": {"cmds": ["dotnet"], "version": ["--version"], "winget": "Microsoft.DotNet.SDK.8"},
    "java": {"cmds": ["java"], "version": ["-version"], "winget": "EclipseAdoptium.Temurin.21.JDK"},
    "go": {"cmds": ["go"], "version": ["version"], "winget": "GoLang.Go"},
    "docker": {"cmds": ["docker"], "version": ["--version"], "winget": "Docker.DockerDesktop"},
}
# Silent switches for local (offline) installers, by tool.
SILENT_EXE = {
    "python": "/quiet InstallAllUsers=0 PrependPath=1 Include_launcher=1",
    "git": "/VERYSILENT /NORESTART /NOCANCEL /SP- /SUPPRESSMSGBOXES",
    "code": "/VERYSILENT /NORESTART /MERGETASKS=!runcode",
    "pwsh": "/quiet", "node": "/quiet", "blender": "/S", "go": "/quiet", "dotnet": "/install /quiet /norestart",
}
SIGNERS = {"python": "Python Software Foundation", "git": "Johannes Schindelin", "code": "Microsoft Corporation"}
PYTHON_DEFAULT = "3.12.10"   # last 3.12 release with official Windows installers


class ExtractError(Exception):
    pass


def is_loopback(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    return host in ("localhost", "::1") or host.startswith("127.")


def open_url(url: str, data=None, headers=None, method=None, timeout=60):
    req = urllib.request.Request(url, data=data, method=method,
                                 headers={"User-Agent": "WONBA/0.1 (+local agent)", **(headers or {})})
    if is_loopback(url):   # never send local traffic through a proxy
        return urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=timeout)
    return urllib.request.urlopen(req, timeout=timeout)


def _check_member(dest: Path, name: str) -> Path:
    n = name.replace("\\", "/")
    if n.startswith("/") or re.match(r"^[A-Za-z]:", n) or ".." in n.split("/"):
        raise ExtractError(f"unsafe path in archive: {name}")
    target = (dest / n).resolve()
    if target != dest and dest not in target.parents:
        raise ExtractError(f"path escapes destination: {name}")
    return target


def safe_extract(archive, dest, max_bytes: int = 2 << 30, max_files: int = 200_000, strip_top: bool = False) -> dict:
    """Extract zip/tar safely: rejects traversal/absolute paths/escaping links; enforces size & count limits."""
    archive, dest = Path(archive), Path(dest).resolve()
    low = archive.name.lower()
    is_zip = low.endswith(".zip") or zipfile.is_zipfile(archive)
    if is_zip:
        z = zipfile.ZipFile(archive)
        entries = [(i.filename, i.is_dir(), i.file_size, i) for i in z.infolist()]
    else:
        try:
            t = tarfile.open(archive)
        except tarfile.TarError as e:
            raise ExtractError(f"unsupported archive: {e}") from e
        entries = [(m.name, m.isdir(), m.size, m) for m in t.getmembers()]
    if len(entries) > max_files:
        raise ExtractError(f"too many files ({len(entries)} > {max_files})")
    if sum(e[2] for e in entries) > max_bytes:
        raise ExtractError(f"archive too large when extracted (> {max_bytes} bytes)")
    for name, *_ in entries:                      # validate everything before writing anything
        _check_member(dest, name)
    tops = {e[0].replace("\\", "/").split("/")[0] for e in entries if e[0].strip("/")}
    top = next(iter(tops)) if strip_top and len(tops) == 1 and any("/" in e[0].strip("/") for e in entries) else ""
    dest.mkdir(parents=True, exist_ok=True)
    count, written = 0, 0
    try:
        for name, is_dir, _, obj in entries:
            rel = name.replace("\\", "/")
            if top:
                rel = rel[len(top):].lstrip("/")
            if not rel:
                continue
            target = _check_member(dest, rel)
            if is_dir:
                target.mkdir(parents=True, exist_ok=True)
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            if is_zip:
                mode = (obj.external_attr >> 16)
                if (mode & 0o170000) == 0o120000:          # symlink inside zip: skip
                    continue
                src = z.open(obj)
            else:
                if obj.issym() or obj.islnk():
                    link = (target.parent / obj.linkname).resolve() if obj.issym() else (dest / obj.linkname).resolve()
                    if link != dest and dest not in link.parents:
                        raise ExtractError(f"link escapes destination: {name} -> {obj.linkname}")
                    if obj.issym() and os.name != "nt":
                        if target.exists() or target.is_symlink():
                            target.unlink()
                        os.symlink(obj.linkname, target)
                    continue
                if not obj.isfile():
                    continue
                src = t.extractfile(obj)
                mode = obj.mode
            with src, open(target, "wb") as out:
                while True:
                    chunk = src.read(1 << 20)
                    if not chunk:
                        break
                    written += len(chunk)
                    if written > max_bytes:                 # do not trust headers (zip bombs)
                        raise ExtractError("extracted data exceeds the size limit")
                    out.write(chunk)
            if os.name != "nt" and mode & 0o111:
                os.chmod(target, (mode & 0o777) | 0o600)
            count += 1
    finally:
        (z if is_zip else t).close()
    return {"ok": True, "files": count, "bytes": written, "dest": str(dest), "stripped": top}


def _node_platform() -> tuple[str, str]:
    mach = _pf.machine().lower()
    arch = "arm64" if mach in ("arm64", "aarch64") else "x64"
    if os.name == "nt":
        return f"win-{arch}", "zip"
    if _pf.system() == "Darwin":
        return f"darwin-{arch}", "tar.gz"
    return f"linux-{arch}", "tar.xz"


class Toolchain:
    def __init__(self, app):
        self.app = app
        self.tools_dir = Path(app.data_dir) / "tools"

    # ------------------------------------------------------------------ PATH
    def _extra_paths(self) -> list:
        return list(self.app.settings.get("toolchain.extra_paths", []) or [])

    def refresh_path(self) -> str:
        """Rebuild PATH: WONBA-managed tool dirs + current PATH + (Windows) registry User and Machine PATH."""
        reg = []
        if self.app.platform == "windows":
            try:
                import winreg
                for hive, key in ((winreg.HKEY_CURRENT_USER, r"Environment"),
                                  (winreg.HKEY_LOCAL_MACHINE, r"SYSTEM\CurrentControlSet\Control\Session Manager\Environment")):
                    try:
                        with winreg.OpenKey(hive, key) as k:
                            val, _ = winreg.QueryValueEx(k, "Path")
                            reg += [os.path.expandvars(p) for p in str(val).split(";")]
                    except OSError:
                        pass
            except ImportError:
                pass
        merged = []
        for p in self._extra_paths() + os.environ.get("PATH", "").split(os.pathsep) + reg:
            if p and p not in merged:
                merged.append(p)
        os.environ["PATH"] = os.pathsep.join(merged)
        return os.environ["PATH"]

    def _add_path(self, directory: Path):
        extras = self._extra_paths()
        if str(directory) not in extras:
            self.app.settings.set("toolchain.extra_paths", [str(directory)] + extras)
        self.refresh_path()

    # ------------------------------------------------------------------ detect
    def detect(self, names=None, visible: bool = False, task_id: str = "") -> dict:
        self.refresh_path()
        out = {}
        for n in (names or list(TOOLS)):
            spec = TOOLS.get(n)
            if not spec:
                out[n] = {"installed": False, "error": "unknown tool"}
                continue
            path = next((p for c in spec["cmds"] if (p := shutil.which(c))), None)
            if not path:
                out[n] = {"installed": False, "path": None, "version": None}
                continue
            text = self._run_version(n, path, spec["version"], visible, task_id)
            m = re.search(r"(\d+\.\d+(?:\.\d+)?)", text or "")
            ver = m.group(1) if m else None
            info = {"installed": bool(ver), "path": path, "version": ver}
            if not ver and "windowsapps" in path.lower():
                info["note"] = "Microsoft Store alias only (not a real installation)"
            out[n] = info
        self.app.events.emit("toolchain_detected", tools=out, task_id=task_id)
        return out

    def _run_version(self, name, path, args, visible, task_id) -> str:
        term = getattr(self.app, "terminal", None)
        if visible and term is not None:
            cmd = (f'& "{path}" ' if self.app.platform == "windows" else f'"{path}" ') + " ".join(args)
            try:
                r = term.run(cmd, task_id=task_id, title=f"check {name}", timeout=60)
                return r.get("output", "") if r.get("exit_code") == 0 else ""
            except PermissionError:
                return ""
        try:
            r = subprocess.run([path] + args, capture_output=True, text=True, timeout=20)
            return (r.stdout or "") + (r.stderr or "") if r.returncode == 0 else ""
        except Exception:
            return ""

    # ------------------------------------------------------------------ plan
    def plan_install(self, name: str, version: str | None = None) -> dict:
        name = "node" if name == "npm" else name
        spec = TOOLS.get(name)
        if not spec:
            return {"tool": name, "method": "unsupported", "note": "unknown tool"}
        plat = self.app.platform
        if plat == "ios":
            return {"tool": name, "method": "unsupported",
                    "note": "iPadOS cannot install programs; use pure-Python packages inside the host app"}
        if plat == "windows" and spec.get("winget") and shutil.which("winget"):
            wid = spec["winget"]
            return {"tool": name, "method": "winget", "id": wid, "source": "winget (vendor's official installer, hash-checked)",
                    "command": f"winget install --id {wid} --exact --source winget --accept-source-agreements "
                               f"--accept-package-agreements --disable-interactivity"}
        if name == "node":
            return {"tool": "node", "method": "official-archive", "version": version or "latest-lts",
                    "dist": self.app.settings.get("toolchain.node_dist", "https://nodejs.org/dist"),
                    "source": "nodejs.org official archive verified with SHASUMS256.txt"}
        if plat == "windows" and name == "python":
            v = version or PYTHON_DEFAULT
            return {"tool": name, "method": "installer", "source": "python.org (Authenticode-verified)",
                    "url": f"https://www.python.org/ftp/python/{v}/python-{v}-amd64.exe",
                    "args": SILENT_EXE["python"], "signer": SIGNERS["python"]}
        if plat == "windows" and name == "git":
            return {"tool": name, "method": "github-release", "repo": "git-for-windows/git",
                    "asset": r"^Git-[\d.]+-64-bit\.exe$", "args": SILENT_EXE["git"], "signer": SIGNERS["git"],
                    "source": "github.com/git-for-windows (SHA-256 from release notes + Authenticode)"}
        pkg = {"python": "python3", "pwsh": "powershell", "code": "code", "java": "openjdk-21-jdk"}.get(name, name)
        cmd = f"brew install {pkg}" if plat == "macos" else f"sudo apt-get install -y {pkg}"
        return {"tool": name, "method": "manual", "command": cmd,
                "note": "needs administrator rights; WONBA does not elevate on its own - run it yourself or provide an installer file"}

    # ------------------------------------------------------------------ download
    def download(self, url: str, dest, sha256: str | None = None, preapproved: bool = False, task_id: str = "",
                 max_bytes: int | None = None) -> dict:
        dest = Path(dest)
        if self.app.offline and not is_loopback(url):
            return {"ok": False, "error": "offline mode: downloads are disabled"}
        if not preapproved:
            try:
                self.app.guard("download", Assessment({"download"}, [f"download {url}"]), f"Download {url}",
                               {"url": url, "dest": str(dest)}, task_id)
            except PermissionError as e:
                return {"ok": False, "error": str(e), "denied": True}
        dest.parent.mkdir(parents=True, exist_ok=True)
        tmp = dest.with_name(dest.name + ".part")
        h, done, last = hashlib.sha256(), 0, 0.0
        try:
            with open_url(url, timeout=60) as r, open(tmp, "wb") as f:
                total = int(r.headers.get("Content-Length") or 0)
                while True:
                    self.app.stop.check()
                    chunk = r.read(1 << 16)
                    if not chunk:
                        break
                    f.write(chunk)
                    h.update(chunk)
                    done += len(chunk)
                    if max_bytes and done > max_bytes:
                        raise ExtractError(f"download exceeds {max_bytes} bytes")
                    if time.time() - last > 0.25:
                        last = time.time()
                        self.app.events.emit("download_progress", url=url, done=done, total=total, task_id=task_id)
            self.app.events.emit("download_progress", url=url, done=done, total=total or done, task_id=task_id, finished=True)
        except Exception as e:  # noqa: BLE001
            tmp.unlink(missing_ok=True)
            if type(e).__name__ == "StoppedError":
                raise
            return {"ok": False, "error": f"download failed: {type(e).__name__}: {e}"}
        digest = h.hexdigest()
        if sha256 and digest.lower() != sha256.lower():
            tmp.unlink(missing_ok=True)
            self.app.audit.record("download_rejected", url=url, expected=sha256, actual=digest)
            return {"ok": False, "error": "SHA256 mismatch - file rejected", "expected": sha256, "actual": digest}
        os.replace(tmp, dest)
        self.app.audit.record("download", url=url, dest=str(dest), bytes=done, sha256=digest, verified=bool(sha256))
        return {"ok": True, "path": str(dest), "bytes": done, "sha256": digest, "verified": bool(sha256)}

    # ------------------------------------------------------------------ install
    def install(self, name: str, task_id: str = "", offline_installer: str | None = None, version: str | None = None,
                preapproved: bool = False) -> dict:
        name = "node" if name == "npm" else name
        if name not in TOOLS:
            return {"ok": False, "error": f"unknown tool '{name}'", "known": sorted(TOOLS)}
        before = self.detect([name]).get(name, {})
        if before.get("installed") and not offline_installer:
            return {"ok": True, "already_installed": True, "tool": name, **before}
        if offline_installer:
            src = Path(offline_installer).expanduser()
            if not src.is_file():
                return {"ok": False, "error": f"installer file not found: {src}"}
            plan = {"tool": name, "method": "offline", "path": str(src), "source": "local file provided by the user"}
            cats = {"install"}
        else:
            plan = self.plan_install(name, version)
            cats = {"install", "download"}
            if plan["method"] in ("manual", "unsupported"):
                return {"ok": False, "error": plan.get("note", "cannot install automatically"), "plan": plan}
            if self.app.offline:
                return {"ok": False, "error": "offline mode: provide a local installer file (offline_installer)", "plan": plan}
        if not preapproved:
            try:
                self.app.guard("tool_install", Assessment(cats, [f"install {name} via {plan['method']}"]),
                               f"Install {name} ({plan['method']}: {plan.get('source', '')})", {"plan": plan}, task_id)
            except PermissionError as e:
                return {"ok": False, "error": str(e), "denied": True, "plan": plan}
        self.app.events.emit("task_step", task_id=task_id, step="install_" + name, title=f"Install {name}",
                             status="running", detail=plan.get("source", ""))
        try:
            step = getattr(self, "_m_" + plan["method"].replace("-", "_"))(name, plan, task_id)
        except PermissionError as e:
            step = {"ok": False, "error": str(e)}
        except Exception as e:  # noqa: BLE001
            if type(e).__name__ == "StoppedError":
                raise
            step = {"ok": False, "error": f"{type(e).__name__}: {e}"}
        after = self.detect([name], visible=True, task_id=task_id).get(name, {})
        ok = bool(step.get("ok")) and bool(after.get("installed"))
        result = {"ok": ok, "tool": name, "method": plan["method"], "plan": plan, "step": step,
                  "verified": bool(after.get("installed")), "version": after.get("version"), "path": after.get("path")}
        if step.get("ok") and not after.get("installed"):
            result["error"] = "installer finished but the tool is still not detected (a restart or new terminal may be needed)"
        elif not step.get("ok"):
            result["error"] = step.get("error", "installation failed")
        self.app.audit.record("tool_install", tool=name, method=plan["method"], ok=ok, version=after.get("version"))
        self.app.events.emit("task_step", task_id=task_id, step="install_" + name, title=f"Install {name}",
                             status="done" if ok else "failed", detail=result.get("error", after.get("version") or ""))
        return result

    def _term(self, command: str, task_id: str, title: str, timeout: int = 3600) -> dict:
        term = getattr(self.app, "terminal", None)
        if term is None:
            return {"ok": False, "error": "live terminal engine unavailable"}
        r = term.run(command, shell="powershell" if self.app.platform == "windows" else "auto", task_id=task_id,
                     title=title, timeout=timeout, preapproved=True)
        return {"ok": r.get("exit_code") == 0, "exit_code": r.get("exit_code"), "command_id": r.get("command_id"),
                "output": (r.get("output") or "")[-3000:], "error": "" if r.get("exit_code") == 0 else f"exit code {r.get('exit_code')}"}

    def _m_winget(self, name, plan, task_id):
        return self._term(plan["command"], task_id, f"Install {name} (winget)")

    def _m_official_archive(self, name, plan, task_id):
        dist = plan["dist"].rstrip("/")
        with open_url(f"{dist}/index.json", timeout=60) as r:
            index = json.loads(r.read())
        want = plan.get("version")
        entry = next((e for e in index if (want in (None, "latest-lts") and e.get("lts"))
                      or e.get("version") in (want, f"v{want}")), None)
        if not entry:
            return {"ok": False, "error": f"no Node.js release matching {want}"}
        v = entry["version"]
        key, ext = _node_platform()
        fname = f"node-{v}-{key}.{ext}"
        with open_url(f"{dist}/{v}/SHASUMS256.txt", timeout=60) as r:
            sums = r.read().decode("utf-8", "replace")
        sha = next((ln.split()[0] for ln in sums.splitlines() if ln.strip().endswith(" " + fname)), None)
        if not sha:
            return {"ok": False, "error": f"{fname} not listed in SHASUMS256.txt - refusing unverified download"}
        archive = self.tools_dir / "_downloads" / fname
        d = self.download(f"{dist}/{v}/{fname}", archive, sha256=sha, preapproved=True, task_id=task_id)
        if not d["ok"]:
            return d
        dest = self.tools_dir / f"node-{v}"
        ex = safe_extract(archive, dest, strip_top=True)
        bindir = dest if os.name == "nt" else dest / "bin"
        self._add_path(bindir)
        return {"ok": True, "version": v, "sha256": sha, "verified_sha256": True, "dest": str(dest),
                "files": ex["files"], "bin": str(bindir)}

    def _authenticode(self, path: Path, signer: str, task_id: str) -> dict:
        if self.app.platform != "windows":
            return {"ok": False, "error": "Authenticode check only available on Windows"}
        r = self._term(f'(Get-AuthenticodeSignature -FilePath "{path}") | Select-Object '
                       f'@{{n="Status";e={{"$($_.Status)"}}}},@{{n="Subject";e={{$_.SignerCertificate.Subject}}}} | ConvertTo-Json',
                       task_id, "verify signature", 120)
        m = re.search(r"\{.*\}", r.get("output", ""), re.S)
        info = json.loads(m.group(0)) if m else {}
        ok = info.get("Status") == "Valid" and signer.lower() in str(info.get("Subject", "")).lower()
        return {"ok": ok, "status": info.get("Status"), "subject": info.get("Subject"),
                "error": "" if ok else f"signature check failed (expected signer '{signer}')"}

    def _run_installer(self, name, path: Path, args: str, task_id: str) -> dict:
        if path.suffix.lower() == ".msi":
            cmd = (f'$p = Start-Process -FilePath msiexec.exe -ArgumentList \'/i "{path}" /qn /norestart\' '
                   f'-Wait -PassThru; exit $p.ExitCode')
        else:
            cmd = f'$p = Start-Process -FilePath "{path}" -ArgumentList \'{args}\' -Wait -PassThru; exit $p.ExitCode'
        return self._term(cmd, task_id, f"Install {name}")

    def _m_installer(self, name, plan, task_id):
        dest = self.tools_dir / "_downloads" / Path(urlparse(plan["url"]).path).name
        d = self.download(plan["url"], dest, sha256=plan.get("sha256"), preapproved=True, task_id=task_id)
        if not d["ok"]:
            return d
        if plan.get("signer"):
            sig = self._authenticode(dest, plan["signer"], task_id)
            if not sig["ok"]:
                return sig
        return self._run_installer(name, dest, plan.get("args", ""), task_id)

    def _m_github_release(self, name, plan, task_id):
        with open_url(f"https://api.github.com/repos/{plan['repo']}/releases/latest",
                      headers={"Accept": "application/vnd.github+json"}) as r:
            rel = json.loads(r.read())
        asset = next((a for a in rel.get("assets", []) if re.match(plan["asset"], a["name"])), None)
        if not asset:
            return {"ok": False, "error": "installer asset not found in the latest release"}
        m = re.search(re.escape(asset["name"]) + r"\s*\|\s*([0-9a-f]{64})", rel.get("body", ""), re.I)
        plan = {**plan, "url": asset["browser_download_url"], "sha256": m.group(1) if m else None}
        return self._m_installer(name, plan, task_id)

    def _m_offline(self, name, plan, task_id):
        src = Path(plan["path"])
        low = src.name.lower()
        if low.endswith((".zip", ".tar.gz", ".tgz", ".tar.xz", ".tar")):
            dest = self.tools_dir / f"{name}-{src.stem.split('.')[0]}"
            ex = safe_extract(src, dest, strip_top=True)
            bindir = next((p for p in (dest / "bin", dest) if any(p.glob(f"{TOOLS[name]['cmds'][0]}*"))), dest)
            self._add_path(bindir)
            return {"ok": True, "dest": str(dest), "files": ex["files"], "bin": str(bindir)}
        if self.app.platform != "windows":
            return {"ok": False, "error": "only archives (.zip/.tar.*) can be installed offline on this platform"}
        if plan.get("signer") or SIGNERS.get(name):
            sig = self._authenticode(src, SIGNERS.get(name, ""), task_id) if SIGNERS.get(name) else {"ok": True}
            if not sig["ok"]:
                return sig
        return self._run_installer(name, src, SILENT_EXE.get(name, "/quiet"), task_id)

    # ------------------------------------------------------------------ tools
    def register_tools(self, registry):
        names = sorted(TOOLS)
        registry.register(Tool(
            "tool_check", "Detect installed developer tools and their versions (python, node, npm, git, ...).",
            {"type": "object", "properties": {"names": {"type": "array", "items": {"type": "string", "enum": names}}}},
            lambda a, c: {"tools": self.detect(a.get("names"), visible=True, task_id=c.task_id)},
            categories=("read",), group="dev", summary=lambda a: "Check tools: " + ", ".join(a.get("names") or ["all"])))
        registry.register(Tool(
            "tool_install", "Install a missing developer tool from its official source (winget / official archive) "
                            "and verify it. Needs the user's approval.",
            {"type": "object", "properties": {"name": {"type": "string", "enum": names},
                                              "version": {"type": "string"}}, "required": ["name"]},
            lambda a, c: self.install(a["name"], c.task_id, version=a.get("version"), preapproved=True),
            categories=("install", "download"), group="dev", network=True,
            summary=lambda a: f"Install {a.get('name')} from its official source"))
        registry.register(Tool(
            "tool_install_offline", "Install a developer tool from an installer file already on this computer "
                                    "(.msi/.exe/.zip/.tar.*). Works without internet. Needs approval.",
            {"type": "object", "properties": {"name": {"type": "string", "enum": names},
                                              "installer_path": {"type": "string"}}, "required": ["name", "installer_path"]},
            lambda a, c: self.install(a["name"], c.task_id, offline_installer=a["installer_path"], preapproved=True),
            categories=("install",), group="dev",
            summary=lambda a: f"Install {a.get('name')} from local file {a.get('installer_path')}"))
