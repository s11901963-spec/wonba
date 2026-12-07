"""Processes, services, applications, URLs, system info and (Windows) settings with undo."""
from __future__ import annotations

import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import time
import webbrowser
from pathlib import Path
from urllib.parse import urlparse

from ..agent.tools import Tool
from ..core.risk import Assessment, CRITICAL_PROCS, analyze_command

WIN_ALIASES = {"calculator": "calc", "الحاسبة": "calc", "notepad": "notepad", "المفكرة": "notepad",
               "paint": "mspaint", "explorer": "explorer", "مستكشف الملفات": "explorer", "cmd": "cmd",
               "powershell": "powershell", "terminal": "wt", "settings": "ms-settings:", "الإعدادات": "ms-settings:",
               "task manager": "taskmgr", "مدير المهام": "taskmgr", "control panel": "control"}
EXEC_EXT = {".exe", ".bat", ".cmd", ".ps1", ".vbs", ".js", ".msi", ".lnk", ".com", ".scr", ".sh", ".app", ".jar"}
# Viewers that only display content: opening one is "execute" (ordinary approval). Everything else that app_open
# starts is a "system_change" (separate approval every time), because an arbitrary program or script can do anything.
SAFE_VIEWERS = {"notepad", "calc", "calculator", "mspaint", "wordpad", "charmap", "snippingtool", "magnify", "osk",
                "xcalc", "xmessage", "xclock", "gnome-calculator", "gnome-text-editor", "gedit", "eog", "evince",
                "okular", "feh", "mousepad", "kate", "kcalc", "ms-settings:", "xdg-open"}
# Beyond risk.CRITICAL_PROCS: never terminated or force-closed by process_kill / app_close.
EXTRA_CRITICAL = {"sshd", "dbus-daemon", "dbus-broker", "xorg", "xwayland", "gdm", "gdm3", "lightdm", "sddm", "cron",
                  "crond", "login", "networkmanager", "udevd", "systemd-journald", "systemd-logind", "registry",
                  "memcompression", "fontdrvhost", "spoolsv", "audiodg", "sihost", "ctfmon", "runtimebroker",
                  "searchhost", "startmenuexperiencehost", "shellexperiencehost", "msmpeng", "securityhealthservice",
                  "taskhostw", "lsm", "wudfhost"}
SETTINGS = {
    "dark_mode": ("Software\\Microsoft\\Windows\\CurrentVersion\\Themes\\Personalize",
                  ["AppsUseLightTheme", "SystemUsesLightTheme"], "ImmersiveColorSet"),
    "show_file_extensions": ("Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\Advanced", ["HideFileExt"], None),
    "show_hidden_files": ("Software\\Microsoft\\Windows\\CurrentVersion\\Explorer\\Advanced", ["Hidden"], None),
}


def _psutil():
    import psutil
    return psutil


def run_internal(app, argv, timeout=30, shell=False) -> subprocess.CompletedProcess:
    """Internal read-only query; recorded in the audit log (not hidden from the user)."""
    t0 = time.time()
    kw = {"creationflags": 0x08000000} if os.name == "nt" else {}
    try:
        cp = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, shell=shell,
                            encoding="utf-8", errors="replace", **kw)
    except Exception as e:  # noqa: BLE001
        cp = subprocess.CompletedProcess(argv, -1, "", f"{type(e).__name__}: {e}")
    if app is not None:
        app.audit.record("internal_command", argv=argv if isinstance(argv, str) else " ".join(map(str, argv)),
                         exit_code=cp.returncode, duration=round(time.time() - t0, 3))
    return cp


def powershell_json(app, script: str, timeout=60):
    exe = shutil.which("pwsh") or shutil.which("powershell") or "powershell"
    cp = run_internal(app, [exe, "-NoProfile", "-NonInteractive", "-Command",
                            "[Console]::OutputEncoding=[Text.Encoding]::UTF8;" + script], timeout)
    if cp.returncode != 0 or not cp.stdout.strip():
        return None
    import json
    try:
        return json.loads(cp.stdout)
    except ValueError:
        return None


class SystemController:
    def __init__(self, app):
        self.app = app
        self._children: dict[int, subprocess.Popen] = {}     # processes started by app_launch/app_open (exit codes)
        app.undo.register("registry_value", self._undo_registry)
        app.undo.register("wallpaper", self._undo_wallpaper)

    # ------------------------------------------------------------------ processes
    def process_list(self, name_filter: str | None = None, sort: str = "cpu", limit: int = 40, pid: int | None = None) -> dict:
        ps = _psutil()
        procs = list(ps.process_iter(["pid", "name", "username", "memory_info", "create_time", "exe", "status",
                                      "ppid", "num_threads"]))
        if pid is not None:
            procs = [p for p in procs if p.pid == int(pid)]
        for p in procs:
            try:
                p.cpu_percent(None)
            except Exception:
                pass
        time.sleep(0.3)
        rows = []
        for p in procs:
            try:
                info = p.info
                if name_filter and name_filter.lower() not in (info.get("name") or "").lower():
                    continue
                rows.append({"pid": info["pid"], "name": info.get("name"), "user": info.get("username"),
                             "cpu": p.cpu_percent(None), "mem_mb": round((info["memory_info"].rss if info.get("memory_info") else 0) / 2**20, 1),
                             "status": info.get("status"), "exe": info.get("exe"), "ppid": info.get("ppid"),
                             "threads": info.get("num_threads")})
            except Exception:
                continue
        key = {"cpu": "cpu", "mem": "mem_mb", "memory": "mem_mb", "pid": "pid", "name": "name"}.get(sort, "cpu")
        rows.sort(key=lambda r: (r[key] is None, r[key]), reverse=key in ("cpu", "mem_mb"))
        vm = ps.virtual_memory()
        return {"count": len(rows), "processes": rows[:limit],
                "system": {"cpu_percent": ps.cpu_percent(None), "cpu_count": os.cpu_count(),
                           "mem_percent": vm.percent, "mem_used_mb": round(vm.used / 2**20), "mem_total_mb": round(vm.total / 2**20)}}

    def _resolve_pids(self, pid=None, name=None) -> list:
        ps = _psutil()
        if pid is not None:
            return [int(pid)] if ps.pid_exists(int(pid)) else []
        if not name:
            return []
        want = re.sub(r"\.exe$", "", name.lower())
        out = []
        for p in ps.process_iter(["pid", "name"]):
            n = re.sub(r"\.exe$", "", (p.info.get("name") or "").lower())
            if n == want and p.pid != os.getpid():
                out.append(p.pid)
        return out

    def process_watch(self, pid: int | None = None, name: str | None = None, seconds: float = 5.0,
                      interval: float = 0.5) -> dict:
        """Sample CPU / memory / threads of a PID (or every process with a name) for N seconds."""
        ps = _psutil()
        seconds = max(0.2, min(float(seconds), 120.0))
        interval = max(0.1, min(float(interval), 10.0))
        pids = self._resolve_pids(pid, name)
        if not pids:
            return {"ok": False, "error": f"no matching process (pid={pid}, name={name})"}
        procs = {}
        for q in pids:
            try:
                p = ps.Process(q)
                p.cpu_percent(None)
                procs[q] = p
            except ps.NoSuchProcess:
                continue
        info = [{"pid": q, "name": p.name()} for q, p in procs.items()]
        samples, t0 = [], time.time()
        ended = False
        while True:
            self.app.stop.check()
            time.sleep(min(interval, max(0.0, seconds - (time.time() - t0))) or 0.01)
            cpu = mem = thr = alive = 0
            for q, p in list(procs.items()):
                try:
                    if p.status() == ps.STATUS_ZOMBIE:
                        self._reap(q)
                        raise ps.NoSuchProcess(q)
                    cpu += p.cpu_percent(None)
                    mem += p.memory_info().rss
                    thr += p.num_threads()
                    alive += 1
                except (ps.NoSuchProcess, ps.AccessDenied):
                    procs.pop(q, None)
            samples.append({"t": round(time.time() - t0, 2), "cpu": round(cpu, 1), "mem_mb": round(mem / 2**20, 1),
                            "threads": thr, "alive": alive})
            if not procs:
                ended = True
                break
            if time.time() - t0 >= seconds:
                break
        live = [x for x in samples if x["alive"]]
        pts = live or samples
        summary = {"samples": len(samples), "duration": round(time.time() - t0, 2),
                   "cpu_avg": round(sum(x["cpu"] for x in pts) / len(pts), 1), "cpu_max": max(x["cpu"] for x in pts),
                   "mem_mb_min": min(x["mem_mb"] for x in pts), "mem_mb_max": max(x["mem_mb"] for x in pts),
                   "mem_mb_avg": round(sum(x["mem_mb"] for x in pts) / len(pts), 1)}
        out = {"targets": info, "summary": summary, "samples": samples[-120:], "ended": ended,
               "still_running": [q for q in procs]}
        if ended and len(info) == 1 and info[0]["pid"] in self._children:
            out["exit_code"] = self._children[info[0]["pid"]].poll()
        return out

    def _reap(self, pid: int):
        ch = self._children.get(pid)
        if ch is not None:
            ch.poll()

    def is_critical(self, pid: int) -> tuple[bool, str]:
        ps = _psutil()
        if pid in (0, 1, 4) or pid == os.getpid():
            return True, "system/WONBA process"
        try:
            p = ps.Process(pid)
            name = re.sub(r"\.exe$", "", (p.name() or "").lower())
            if name in CRITICAL_PROCS or name in EXTRA_CRITICAL:
                return True, f"critical system process '{name}'"
            if pid in {q.pid for q in ps.Process(os.getpid()).parents()}:
                return True, "parent of WONBA"
        except ps.NoSuchProcess:
            return False, ""
        return False, ""

    def process_kill(self, pid: int, tree: bool = True, timeout: float = 5.0) -> dict:
        ps = _psutil()
        crit, why = self.is_critical(int(pid))
        if crit:
            return {"ok": False, "error": f"refused: {why}"}
        try:
            root = ps.Process(int(pid))
        except ps.NoSuchProcess:
            return {"ok": False, "error": f"no process {pid}"}
        try:
            before = {"name": root.name(), "exe": root.exe(), "cmdline": " ".join(root.cmdline())[:300]}
        except Exception:
            before = {}
        victims = (root.children(recursive=True) if tree else []) + [root]
        for p in victims:
            try:
                p.terminate()
            except ps.NoSuchProcess:
                pass
        gone, alive = ps.wait_procs(victims, timeout=timeout)
        for p in alive:
            try:
                p.kill()
            except ps.NoSuchProcess:
                pass
        gone2, alive2 = ps.wait_procs(alive, timeout=timeout)
        killed = [p.pid for p in gone + gone2]
        self.app.events.emit("process_killed", pid=int(pid), killed=killed)
        exit_code = next((getattr(p, "returncode", None) for p in gone + gone2 if p.pid == int(pid)), None)
        if exit_code is None and int(pid) in self._children:
            exit_code = self._children[int(pid)].poll()
        still = [p.pid for p in alive2]
        out = {"pid": int(pid), "target": before, "killed": killed, "still_alive": still, "exit_code": exit_code,
               "exists_after": ps.pid_exists(int(pid)) and not self._is_zombie(int(pid))}
        if still:
            out.update(ok=False, error=f"process(es) still alive after kill: {still}")
        return out

    @staticmethod
    def _is_zombie(pid: int) -> bool:
        ps = _psutil()
        try:
            return ps.Process(pid).status() == ps.STATUS_ZOMBIE
        except ps.NoSuchProcess:
            return True

    # ------------------------------------------------------------------ services
    def service_list(self, name_filter: str | None = None, limit: int = 300) -> dict:
        rows = []
        if os.name == "nt":
            ps = _psutil()
            for s in ps.win_service_iter():
                try:
                    d = s.as_dict()
                except Exception:
                    continue
                rows.append({"name": d["name"], "display": d.get("display_name"), "status": d.get("status"),
                             "start": d.get("start_type"), "pid": d.get("pid")})
        elif shutil.which("systemctl"):
            cp = run_internal(self.app, ["systemctl", "list-units", "--type=service", "--all", "--no-pager",
                                         "--plain", "--no-legend"], 20)
            for line in cp.stdout.splitlines():
                parts = line.split(None, 4)
                if len(parts) >= 4:
                    rows.append({"name": parts[0], "status": parts[3], "active": parts[2],
                                 "display": parts[4] if len(parts) > 4 else ""})
        if name_filter:
            f = name_filter.lower()
            rows = [r for r in rows if f in (r["name"] or "").lower() or f in (r.get("display") or "").lower()]
        return {"count": len(rows), "services": rows[:limit],
                "note": "" if rows or os.name == "nt" or shutil.which("systemctl") else "no service manager found"}

    def service_control(self, name: str, action: str) -> dict:
        if action not in ("start", "stop", "restart"):
            return {"ok": False, "error": "action must be start|stop|restart"}
        if not re.fullmatch(r"[\w.@:\- ]{1,128}", name):
            return {"ok": False, "error": "invalid service name"}
        if os.name == "nt":
            verb = {"start": "Start-Service", "stop": "Stop-Service", "restart": "Restart-Service"}[action]
            cmd, shell = f"{verb} -Name '{name}'", "powershell"
        else:
            cmd, shell = f"systemctl {action} {name}", "bash"
        term = getattr(self.app, "terminal", None)
        if term is None:
            return {"ok": False, "error": "terminal module unavailable"}
        r = term.run(cmd, shell=shell, timeout=120, preapproved=True, title=f"service {action} {name}")
        return {"ok": r.get("exit_code") == 0, "exit_code": r.get("exit_code"), "output": r.get("output", "")[-2000:]}

    # ------------------------------------------------------------------ applications & URLs
    def _start_menu_links(self):
        dirs = [Path(os.environ.get("ProgramData", "C:/ProgramData")) / "Microsoft/Windows/Start Menu/Programs",
                Path(os.environ.get("APPDATA", "")) / "Microsoft/Windows/Start Menu/Programs"]
        for d in dirs:
            if d.is_dir():
                yield from d.rglob("*.lnk")

    def _app_paths(self, exe: str):
        import winreg
        for hive in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
            try:
                with winreg.OpenKey(hive, rf"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths\{exe}") as k:
                    val, _ = winreg.QueryValueEx(k, "")
                    if val:
                        return os.path.expandvars(val.strip('"'))
            except OSError:
                continue
        return None

    def app_launch(self, name: str, args: list | None = None, cwd: str | None = None) -> dict:
        args = [str(a) for a in (args or [])]
        target = WIN_ALIASES.get(name.strip().lower(), name.strip()) if os.name == "nt" else name.strip()
        p = Path(os.path.expandvars(os.path.expanduser(target)))
        method, proc = None, None
        if os.name == "nt":
            if target.endswith(":"):                                     # ms-settings: etc.
                os.startfile(target)
                method = "uri"
            elif p.exists():
                proc = subprocess.Popen([str(p), *args], cwd=cwd) if p.suffix.lower() == ".exe" else None
                if proc is None:
                    os.startfile(str(p))
                method = "path"
            else:
                exe = target if target.lower().endswith(".exe") else target + ".exe"
                found = shutil.which(target) or self._app_paths(exe)
                if found:
                    proc = subprocess.Popen([found, *args], creationflags=0x00000008 | 0x00000200, cwd=cwd)
                    method = "path_search"
                else:
                    want = target.lower()
                    links = sorted((l for l in self._start_menu_links() if want in l.stem.lower()), key=lambda l: len(l.stem))
                    if links:
                        os.startfile(str(links[0]))
                        method, target = "start_menu", str(links[0])
                    else:
                        apps = powershell_json(self.app, f"Get-StartApps | Where-Object {{$_.Name -like '*{want.replace(chr(39), '')}*'}} | Select-Object -First 1 Name,AppID | ConvertTo-Json")
                        if apps and apps.get("AppID"):
                            subprocess.Popen(["explorer.exe", f"shell:AppsFolder\\{apps['AppID']}"])
                            method, target = "store_app", apps["Name"]
        elif sys.platform == "darwin":
            proc = subprocess.Popen(["open", "-a", target, *(["--args", *args] if args else [])])
            method = "open -a"
        else:
            found = str(p) if p.exists() else shutil.which(target)
            if found:
                proc = subprocess.Popen([found, *args], start_new_session=True, cwd=cwd,
                                        stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                method = "exec"
        if not method:
            return {"ok": False, "error": f"application not found: {name}"}
        if proc is not None:
            self._children[proc.pid] = proc
        out = {"name": name, "target": target, "method": method, "pid": proc.pid if proc else None}
        self.app.events.emit("app_launched", **out)
        return out

    # ---- app_open / app_close (with evidence)
    @staticmethod
    def launch_is_safe_viewer(name: str, args=None) -> bool:
        """True only for a known display-only viewer opened with plain (non-flag, non-executable) arguments."""
        base = re.sub(r"\.exe$", "", os.path.basename(str(name).strip().lower()))
        if base not in SAFE_VIEWERS:
            return False
        for a in args or []:
            a = str(a)
            if a.startswith(("-", "/")) and not os.path.exists(a) or Path(a).suffix.lower() in EXEC_EXT \
                    or re.search(r"[;&|`$<>]", a):
                return False
        return True

    def _windows_of(self, pids=None, title=None) -> list:
        desk = getattr(self.app, "desktop", None)
        if desk is None:
            return []
        try:
            wins = desk.window_list(300)["windows"]
        except Exception:
            return []
        if pids is not None:
            return [w for w in wins if w.get("pid") in pids]
        t = (title or "").lower()
        return [w for w in wins if t and t in (w.get("title") or "").lower()]

    def app_open(self, name: str, args: list | None = None, cwd: str | None = None, wait: float = 3.0) -> dict:
        t0 = time.time()
        wait = max(0.0, min(float(wait), 30.0))
        if cwd:
            cwd = os.path.abspath(os.path.expanduser(cwd))
            if not os.path.isdir(cwd):
                return {"ok": False, "error": f"cwd is not a directory: {cwd}"}
        before = self._all_handles()
        r = self.app_launch(name, args, cwd)
        if r.get("ok") is False:
            return r
        pid = r.get("pid")
        windows, exit_code = [], None
        while True:
            if pid:
                exit_code = self._children[pid].poll() if pid in self._children else None
                windows = self._windows_of({pid} | self._descendants(pid))
            else:
                windows = self._windows_of(title=os.path.splitext(os.path.basename(str(name)))[0])
            if windows or exit_code is not None or time.time() - t0 >= wait:
                break
            time.sleep(0.15)
        ps = _psutil()
        proc_info = {}
        if pid:
            try:
                p = ps.Process(pid)
                if p.status() != ps.STATUS_ZOMBIE:
                    proc_info = {"name": p.name(), "exe": p.exe(), "cmdline": " ".join(p.cmdline())[:300]}
            except (ps.NoSuchProcess, ps.AccessDenied):
                pass
        running = bool(proc_info) if pid else None
        out = {**r, "running": running, "exit_code": exit_code, "process": proc_info, "windows": windows[:10],
               "waited": round(time.time() - t0, 2), "safe_viewer": self.launch_is_safe_viewer(name, args)}
        if exit_code not in (None, 0) and not windows:
            # some programs (explorer, a browser already running) pass the request to their running copy and exit:
            # a NEW window of a process with the same name is the evidence that it opened
            stem = os.path.splitext(os.path.basename(str(name)))[0].lower()
            time.sleep(0.8)
            handed = [w for w in self._all_windows() if w.get("handle") not in before
                      and os.path.splitext(str(w.get("process") or ""))[0].lower() == stem]
            if handed:
                out.update(windows=handed[:10], handed_off=True)
            else:
                out.update(ok=False, error=f"the program exited immediately with code {exit_code}")
        return out

    def _all_windows(self) -> list:
        desk = getattr(self.app, "desktop", None)
        if desk is None:
            return []
        try:
            return desk.window_list(300)["windows"]
        except Exception:
            return []

    def _all_handles(self) -> set:
        return {w.get("handle") for w in self._all_windows()}

    @staticmethod
    def _descendants(pid: int) -> set:
        ps = _psutil()
        try:
            return {c.pid for c in ps.Process(pid).children(recursive=True)}
        except Exception:
            return set()

    def app_close(self, name: str | None = None, pid: int | None = None, force: bool = False, timeout: float = 5.0,
                  task_id: str = "") -> dict:
        ps = _psutil()
        pids = self._resolve_pids(pid, name)
        if not pids:
            return {"ok": False, "error": f"no matching process (pid={pid}, name={name})"}
        refused = {}
        for q in list(pids):
            crit, why = self.is_critical(q)
            if crit:
                refused[q] = why
                pids.remove(q)
        if not pids:
            return {"ok": False, "error": "refused: " + "; ".join(refused.values()), "refused": refused}
        wins = self._windows_of(set(pids))
        desk = getattr(self.app, "desktop", None)
        closed_windows, method = [], "window_close"
        for w in wins:
            try:
                res = desk.window_manage("close", handle=w["handle"], wait=0.0)
                closed_windows.append({"handle": w["handle"], "title": w["title"], "requested": res.get("requested")})
            except Exception as e:  # noqa: BLE001
                closed_windows.append({"handle": w["handle"], "title": w.get("title"), "error": str(e)})
        if not wins:
            method = "terminate_signal"
            for q in pids:
                try:
                    if os.name == "nt":
                        run_internal(self.app, ["taskkill", "/PID", str(q)], 10)
                    else:
                        ps.Process(q).terminate()
                except ps.NoSuchProcess:
                    pass
        procs = []
        for q in pids:
            try:
                procs.append(ps.Process(q))
            except ps.NoSuchProcess:
                pass
        deadline = time.time() + max(0.5, float(timeout))
        while time.time() < deadline:
            for q in pids:
                self._reap(q)
            if all(self._is_zombie(p.pid) or not p.is_running() for p in procs):
                break
            time.sleep(0.1)
        alive = [p.pid for p in procs if p.is_running() and not self._is_zombie(p.pid)]
        out = {"pids": pids, "method": method, "windows_closed": closed_windows, "forced": False, "still_running": alive,
               "refused": refused, "exit_codes": {q: self._children[q].poll() for q in pids if q in self._children}}
        if alive and force:
            dec = self.app.approvals.request("app_close_force", Assessment().add("destructive", f"force-kill {alive}; unsaved work is lost"),
                                             f"force-kill {alive}", {"pids": alive}, task_id)
            if not dec.approved:
                out.update(ok=False, error=f"force-kill not approved ({dec.mode}); the program is still running")
                return out
            for q in alive:
                kr = self.process_kill(q, tree=True)
                if kr.get("exit_code") is not None:
                    out["exit_codes"][q] = kr["exit_code"]
            out["forced"] = True
            time.sleep(0.2)
            out["still_running"] = [q for q in alive if _psutil().pid_exists(q) and not self._is_zombie(q)]
        if out["still_running"]:
            out.update(ok=False, error=f"still running after {'force-kill' if out['forced'] else 'graceful close'}: "
                       f"{out['still_running']}" + ("" if force else " (retry with force=true; needs a separate approval)"))
        else:
            out["closed"] = True
        self.app.events.emit("app_closed", pids=pids, forced=out["forced"], ok=not out["still_running"])
        return out

    def open_url(self, url: str) -> dict:
        if not re.match(r"^(https?|file)://", url):
            return {"ok": False, "error": "only http(s):// and file:// URLs"}
        ok = webbrowser.open(url, new=2)
        self.app.events.emit("url_opened", url=url, ok=bool(ok))
        return {"url": url, "opened": bool(ok)}

    def open_path(self, path: str) -> dict:
        p = Path(os.path.expanduser(path))
        if not p.exists():
            return {"ok": False, "error": f"not found: {p}"}
        if os.name == "nt":
            os.startfile(str(p))
        elif sys.platform == "darwin":
            subprocess.Popen(["open", str(p)])
        else:
            opener = shutil.which("xdg-open")
            if not opener:
                return {"ok": False, "error": "xdg-open not available"}
            subprocess.Popen([opener, str(p)], start_new_session=True)
        self.app.events.emit("path_opened", path=str(p))
        return {"path": str(p), "opened": True}

    def system_info(self) -> dict:
        ps = _psutil()
        vm = ps.virtual_memory()
        return {"os": platform.platform(), "system": platform.system(), "release": platform.release(),
                "machine": platform.machine(), "hostname": socket.gethostname(),
                "user": os.environ.get("USERNAME") or os.environ.get("USER"), "python": sys.version.split()[0],
                "cpu_count": os.cpu_count(), "ram_gb": round(vm.total / 2**30, 1), "ram_used_pct": vm.percent,
                "boot_time": ps.boot_time(), "uptime_h": round((time.time() - ps.boot_time()) / 3600, 1),
                "admin": self.app.caps.admin, "workspace": str(self.app.workspace)}

    # ------------------------------------------------------------------ Windows settings (undoable)
    def _reg_read(self, key, name):
        import winreg
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key) as k:
                val, typ = winreg.QueryValueEx(k, name)
                return True, val, typ
        except OSError:
            return False, None, None

    def _reg_write(self, key, name, value, typ):
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.SetValueEx(k, name, 0, typ, value)

    def _reg_delete(self, key, name):
        import winreg
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key, 0, winreg.KEY_SET_VALUE) as k:
            winreg.DeleteValue(k, name)

    @staticmethod
    def _broadcast(area: str | None):
        if os.name != "nt" or not area:
            return
        import ctypes
        res = ctypes.c_size_t()
        ctypes.windll.user32.SendMessageTimeoutW(0xFFFF, 0x001A, 0, ctypes.c_wchar_p(area), 0x0002, 3000, ctypes.byref(res))

    def setting_get(self, name: str) -> dict:
        if os.name != "nt":
            return {"ok": False, "error": "settings control is implemented for Windows"}
        if name == "wallpaper":
            import ctypes
            buf = ctypes.create_unicode_buffer(520)
            ctypes.windll.user32.SystemParametersInfoW(0x0073, 520, buf, 0)
            return {"name": name, "value": buf.value}
        if name.startswith("env:"):
            ok, val, _ = self._reg_read("Environment", name[4:])
            return {"name": name, "value": val if ok else None}
        if name not in SETTINGS:
            return {"ok": False, "error": f"unknown setting; known: {sorted(SETTINGS) + ['wallpaper', 'env:NAME']}"}
        key, names, _ = SETTINGS[name]
        ok, val, _ = self._reg_read(key, names[0])
        if name == "dark_mode":
            return {"name": name, "value": ok and val == 0}
        if name == "show_file_extensions":
            return {"name": name, "value": ok and val == 0}
        return {"name": name, "value": ok and val == 1}

    def setting_set(self, name: str, value, task_id: str = "") -> dict:
        if os.name != "nt":
            return {"ok": False, "error": "settings control is implemented for Windows"}
        import winreg
        if name == "wallpaper":
            import ctypes
            old = self.setting_get("wallpaper")["value"]
            if not Path(str(value)).is_file():
                return {"ok": False, "error": "wallpaper file not found"}
            ctypes.windll.user32.SystemParametersInfoW(0x0014, 0, str(value), 0x01 | 0x02)
            uid = self.app.undo.record("wallpaper", f"wallpaper -> {value}", {"old": old}, task_id)
            return {"name": name, "value": str(value), "undo_id": uid}
        if name.startswith("env:"):
            var = name[4:]
            existed, old, typ = self._reg_read("Environment", var)
            new_typ = winreg.REG_EXPAND_SZ if "%" in str(value) else winreg.REG_SZ
            self._reg_write("Environment", var, str(value), new_typ)
            self._broadcast("Environment")
            uid = self.app.undo.record("registry_value", f"user env {var}", {"key": "Environment", "name": var,
                                       "existed": existed, "old": old, "type": typ, "broadcast": "Environment"}, task_id)
            return {"name": name, "value": value, "undo_id": uid}
        if name not in SETTINGS:
            return {"ok": False, "error": f"unknown setting {name}"}
        key, names, area = SETTINGS[name]
        flag = bool(value) if not isinstance(value, str) else value.lower() in ("1", "true", "on", "yes", "نعم")
        regval = {"dark_mode": 0 if flag else 1, "show_file_extensions": 0 if flag else 1,
                  "show_hidden_files": 1 if flag else 2}[name]
        undo_ids = []
        for n in names:
            existed, old, typ = self._reg_read(key, n)
            self._reg_write(key, n, regval, winreg.REG_DWORD)
            undo_ids.append(self.app.undo.record("registry_value", f"{name} ({n})", {"key": key, "name": n,
                            "existed": existed, "old": old, "type": typ, "broadcast": area}, task_id))
        self._broadcast(area)
        return {"name": name, "value": flag, "undo_ids": undo_ids,
                "note": "Explorer may need a refresh (F5) for folder view settings"}

    def _undo_registry(self, d, force):
        if d.get("existed"):
            self._reg_write(d["key"], d["name"], d["old"], d["type"])
        else:
            try:
                self._reg_delete(d["key"], d["name"])
            except OSError:
                pass
        self._broadcast(d.get("broadcast"))
        return f"restored HKCU\\{d['key']}\\{d['name']}"

    def _undo_wallpaper(self, d, force):
        import ctypes
        ctypes.windll.user32.SystemParametersInfoW(0x0014, 0, d.get("old") or "", 0x01 | 0x02)
        return "restored previous wallpaper"

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        S, I = {"type": "string"}, {"type": "integer"}

        def kill_assess(a, ctx):
            r = Assessment().add("process_control", f"terminate pid {a.get('pid')}")
            r.add("destructive", f"terminating pid {a.get('pid')} can lose unsaved work")
            crit, why = self.is_critical(int(a.get("pid", 0)))
            if crit:
                r.add("destructive", why)
            return r

        def url_assess(a, ctx):
            host = (urlparse(a.get("url", "")).hostname or "").lower()
            if a.get("url", "").startswith("file://") or host in ("127.0.0.1", "localhost", "::1"):
                return Assessment({"read"})
            return Assessment({"network"}, [f"opens {host} in the browser"])

        def launch_assess(a, ctx):
            r = Assessment().add("execute", f"launch {a.get('name')}")
            if a.get("args"):
                r.merge(analyze_command(" ".join([a["name"], *map(str, a["args"])]), workspace=str(self.app.workspace)))
            return r

        def open_assess(a, ctx):
            if self.launch_is_safe_viewer(a.get("name", ""), a.get("args")):
                return Assessment().add("execute", f"open viewer {a.get('name')}")
            r = Assessment().add("system_change", f"start program {a.get('name')} (arbitrary program: separate approval)")
            r.add("execute", "")
            if a.get("args"):
                r.merge(analyze_command(" ".join([a["name"], *map(str, a["args"])]), workspace=str(self.app.workspace)))
            return r

        def close_assess(a, ctx):
            r = Assessment().add("destructive", "closing an application can lose unsaved work")
            if a.get("force"):
                r.add("process_control", "force-kill if the graceful close fails (separate approval at that moment)")
            return r

        T = Tool
        N = {"type": "number"}
        reg.register(T("process_list", "List running processes with CPU % and memory (filter by name/pid, sort by cpu|mem).",
                       {"type": "object", "properties": {"name": S, "sort": S, "limit": I, "pid": I}},
                       lambda a, c: self.process_list(a.get("name"), a.get("sort", "cpu"), a.get("limit", 40), a.get("pid")),
                       group="system"))
        reg.register(T("process_watch", "Sample CPU, memory and threads of a PID or process name for N seconds; returns samples and min/avg/max.",
                       {"type": "object", "properties": {"pid": I, "name": S, "seconds": N, "interval": N}},
                       lambda a, c: self.process_watch(a.get("pid"), a.get("name"), a.get("seconds", 5), a.get("interval", 0.5)),
                       group="system", summary=lambda a: f"watch {a.get('pid') or a.get('name')} for {a.get('seconds', 5)}s"))
        reg.register(T("app_open", "Open a program by name or path with arguments (resolved via PATH, App Paths, Start menu). "
                       "Returns pid, running state, exit code and the windows it opened.",
                       {"type": "object", "properties": {"name": S, "args": {"type": "array", "items": S}, "cwd": S, "wait": N},
                        "required": ["name"]},
                       lambda a, c: self.app_open(a["name"], a.get("args"), a.get("cwd"), a.get("wait", 3)),
                       assess=open_assess, group="system", platforms=("windows", "linux", "macos"),
                       summary=lambda a: f"open program {a.get('name')} {' '.join(map(str, a.get('args') or []))}"[:200]))
        reg.register(T("app_close", "Close an application gracefully (window close request, then SIGTERM/WM_CLOSE). "
                       "force=true additionally force-kills if it is still running, after a separate approval.",
                       {"type": "object", "properties": {"name": S, "pid": I, "force": {"type": "boolean"}, "timeout": N}},
                       lambda a, c: self.app_close(a.get("name"), a.get("pid"), bool(a.get("force")), a.get("timeout", 5), c.task_id),
                       assess=close_assess, group="system", platforms=("windows", "linux", "macos"),
                       summary=lambda a: f"close {a.get('name') or a.get('pid')}" + (" (force)" if a.get("force") else "")))
        reg.register(T("process_kill", "Terminate a process (and its children).",
                       {"type": "object", "properties": {"pid": I, "tree": {"type": "boolean"}}, "required": ["pid"]},
                       lambda a, c: self.process_kill(a["pid"], a.get("tree", True)), assess=kill_assess, group="system",
                       summary=lambda a: f"kill process {a.get('pid')}"))
        reg.register(T("service_list", "List system services.", {"type": "object", "properties": {"name": S}},
                       lambda a, c: self.service_list(a.get("name")), group="system"))
        reg.register(T("service_control", "Start/stop/restart a service.",
                       {"type": "object", "properties": {"name": S, "action": {"type": "string", "enum": ["start", "stop", "restart"]}},
                        "required": ["name", "action"]},
                       lambda a, c: self.service_control(a["name"], a["action"]), categories=("service_control", "privileged"),
                       group="system", summary=lambda a: f"{a.get('action')} service {a.get('name')}"))
        reg.register(T("app_launch", "Open an application by name or path (e.g. notepad, calc, code, blender).",
                       {"type": "object", "properties": {"name": S, "args": {"type": "array", "items": S}}, "required": ["name"]},
                       lambda a, c: self.app_launch(a["name"], a.get("args")), assess=launch_assess, group="system",
                       platforms=("windows", "linux", "macos"), summary=lambda a: f"open {a.get('name')}"))
        reg.register(T("open_url", "Open a URL in the default browser.", {"type": "object", "properties": {"url": S}, "required": ["url"]},
                       lambda a, c: self.open_url(a["url"]), assess=url_assess, group="system",
                       platforms=("windows", "linux", "macos"), summary=lambda a: f"open {a.get('url')}"))
        reg.register(T("system_info", "Basic system information.", {"type": "object", "properties": {}},
                       lambda a, c: self.system_info(), group="system"))
        reg.register(T("setting_get", "Read a Windows setting: dark_mode, show_file_extensions, show_hidden_files, wallpaper, env:NAME.",
                       {"type": "object", "properties": {"name": S}, "required": ["name"]},
                       lambda a, c: self.setting_get(a["name"]), group="system", platforms=("windows",)))
        reg.register(T("setting_set", "Change a Windows setting (undoable): dark_mode, show_file_extensions, show_hidden_files, wallpaper, env:NAME.",
                       {"type": "object", "properties": {"name": S, "value": {}}, "required": ["name", "value"]},
                       lambda a, c: self.setting_set(a["name"], a["value"], c.task_id), categories=("system_change",),
                       group="system", platforms=("windows",), summary=lambda a: f"set {a.get('name')} = {a.get('value')}"))
