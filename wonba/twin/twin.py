"""Digital twin: a measured map of the computer (hardware, software, processes, services, PATH),
snapshots + diffs, impact prediction for proposed changes, and health findings."""
from __future__ import annotations

import json
import os
import platform
import re
import shutil
import socket
import sys
import time
from pathlib import Path

from ..agent.tools import Tool
from ..control.system import powershell_json, run_internal
from ..core.risk import CRITICAL_PROCS, analyze_command, assess_path, norm_path, system_roots

PATH_TOOLS = ["python", "python3", "py", "pip", "node", "npm", "npx", "git", "pwsh", "powershell", "code",
              "winget", "java", "go", "dotnet", "docker", "blender", "tesseract", "ffmpeg", "cmake", "gcc"]


def _psutil():
    import psutil
    return psutil


def _path_sep():
    return os.pathsep


def which_map(cmds, path_value: str) -> dict:
    return {c: shutil.which(c, path=path_value) for c in cmds}


class DigitalTwin:
    def __init__(self, app):
        self.app = app

    # ------------------------------------------------------------------ inventory
    def inventory(self, include_apps: bool = True) -> dict:
        ps = _psutil()
        vm, sw = ps.virtual_memory(), ps.swap_memory()
        inv = {
            "ts": time.time(),
            "os": {"platform": platform.platform(), "system": platform.system(), "release": platform.release(),
                   "version": platform.version(), "machine": platform.machine(), "hostname": socket.gethostname(),
                   "user": os.environ.get("USERNAME") or os.environ.get("USER"), "python": sys.version.split()[0],
                   "admin": self.app.caps.admin, "boot_time": ps.boot_time()},
            "cpu": {"model": self._cpu_model(), "physical": ps.cpu_count(False), "logical": ps.cpu_count(True),
                    "freq_mhz": round(ps.cpu_freq().current) if ps.cpu_freq() else None,
                    "usage_pct": ps.cpu_percent(0.3)},
            "memory": {"total_gb": round(vm.total / 2**30, 2), "available_gb": round(vm.available / 2**30, 2),
                       "used_pct": vm.percent, "swap_gb": round(sw.total / 2**30, 2), "swap_used_pct": sw.percent},
            "disks": self._disks(), "gpu": self._gpus(), "battery": self._battery(), "network": self._network(),
            "displays": self._displays(),
            "path_entries": [p for p in os.environ.get("PATH", "").split(os.pathsep) if p],
            "path_tools": {k: v for k, v in which_map(PATH_TOOLS, os.environ.get("PATH", "")).items() if v},
            "process_count": len(ps.pids()),
        }
        tc = getattr(self.app, "toolchain", None)
        if tc is not None:
            try:
                inv["toolchain"] = tc.detect()
            except Exception as e:  # noqa: BLE001
                inv["toolchain_error"] = str(e)
        if include_apps:
            inv["apps"] = self._installed_apps()
            inv["startup"] = self._startup_items()
        system = getattr(self.app, "system", None)
        if system is not None:
            try:
                svcs = system.service_list(limit=5000)["services"]
                inv["services"] = {"total": len(svcs),
                                   "running": sum(1 for s in svcs if (s.get("status") or "").lower() in ("running", "active"))}
            except Exception:
                pass
        return inv

    def _cpu_model(self):
        if sys.platform.startswith("linux"):
            try:
                for line in open("/proc/cpuinfo", encoding="utf-8"):
                    if line.startswith("model name"):
                        return line.split(":", 1)[1].strip()
            except OSError:
                pass
        if os.name == "nt":
            try:
                import winreg
                with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, r"HARDWARE\DESCRIPTION\System\CentralProcessor\0") as k:
                    return winreg.QueryValueEx(k, "ProcessorNameString")[0].strip()
            except OSError:
                pass
        return platform.processor() or platform.machine()

    def _disks(self):
        ps = _psutil()
        out = []
        for p in ps.disk_partitions(all=False):
            if p.fstype in ("squashfs", "tmpfs", "devtmpfs", "overlay") or p.mountpoint.startswith(("/snap", "/proc", "/sys")):
                continue
            try:
                u = ps.disk_usage(p.mountpoint)
            except Exception:
                continue
            out.append({"device": p.device, "mount": p.mountpoint, "fs": p.fstype, "total_gb": round(u.total / 2**30, 1),
                        "free_gb": round(u.free / 2**30, 1), "used_pct": u.percent})
        if not out:
            u = ps.disk_usage(str(Path.home()))
            out.append({"device": "home", "mount": str(Path.home()), "fs": "", "total_gb": round(u.total / 2**30, 1),
                        "free_gb": round(u.free / 2**30, 1), "used_pct": u.percent})
        return out

    def _gpus(self):
        if os.name == "nt":
            data = powershell_json(self.app, "Get-CimInstance Win32_VideoController | Select-Object Name,DriverVersion,"
                                             "AdapterRAM,CurrentHorizontalResolution,CurrentVerticalResolution | ConvertTo-Json")
            if data is None:
                return []
            data = data if isinstance(data, list) else [data]
            return [{"name": g.get("Name"), "driver": g.get("DriverVersion"),
                     "vram_gb": round((g.get("AdapterRAM") or 0) / 2**30, 1)} for g in data]
        if shutil.which("lspci"):
            cp = run_internal(self.app, ["lspci"], 15)
            return [{"name": l.split(": ", 1)[-1]} for l in cp.stdout.splitlines() if re.search(r"VGA|3D|Display", l)]
        drm = Path("/sys/class/drm")
        if drm.is_dir():
            return [{"name": p.name} for p in drm.iterdir() if re.fullmatch(r"card\d+", p.name)]
        return []

    def _battery(self):
        try:
            b = _psutil().sensors_battery()
        except Exception:
            b = None
        return None if b is None else {"percent": b.percent, "plugged": b.power_plugged,
                                       "secs_left": None if b.secsleft < 0 else b.secsleft}

    def _network(self):
        ps = _psutil()
        stats, out = ps.net_if_stats(), []
        for name, addrs in ps.net_if_addrs().items():
            st = stats.get(name)
            out.append({"name": name, "up": bool(st and st.isup), "speed_mbps": st.speed if st else None,
                        "ipv4": [a.address for a in addrs if a.family == socket.AF_INET]})
        return out

    def _displays(self):
        try:
            if os.name == "nt":
                import ctypes
                u = ctypes.windll.user32
                return [{"width": u.GetSystemMetrics(78), "height": u.GetSystemMetrics(79),
                         "monitors": u.GetSystemMetrics(80)}]
            if os.environ.get("DISPLAY"):
                from Xlib import display as xd
                d = xd.Display()
                try:
                    s = d.screen()
                    return [{"width": s.width_in_pixels, "height": s.height_in_pixels, "display": os.environ["DISPLAY"]}]
                finally:
                    d.close()
        except Exception:
            pass
        return []

    def _installed_apps(self):
        if os.name != "nt":
            return []
        import winreg
        out, seen = [], set()
        roots = [(winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"),
                 (winreg.HKEY_LOCAL_MACHINE, r"SOFTWARE\WOW6432Node\Microsoft\Windows\CurrentVersion\Uninstall"),
                 (winreg.HKEY_CURRENT_USER, r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall")]
        for hive, path in roots:
            try:
                with winreg.OpenKey(hive, path) as k:
                    for i in range(winreg.QueryInfoKey(k)[0]):
                        try:
                            with winreg.OpenKey(k, winreg.EnumKey(k, i)) as sk:
                                def v(n):
                                    try:
                                        return winreg.QueryValueEx(sk, n)[0]
                                    except OSError:
                                        return None
                                name = v("DisplayName")
                                if not name or v("SystemComponent") == 1 or name in seen:
                                    continue
                                seen.add(name)
                                out.append({"name": name, "version": v("DisplayVersion"), "publisher": v("Publisher"),
                                            "location": v("InstallLocation"), "size_mb": round((v("EstimatedSize") or 0) / 1024, 1),
                                            "uninstall": v("UninstallString"), "scope": "user" if hive == winreg.HKEY_CURRENT_USER else "machine"})
                        except OSError:
                            continue
            except OSError:
                continue
        return sorted(out, key=lambda a: a["name"].lower())

    def _startup_items(self):
        items = []
        if os.name == "nt":
            import winreg
            for hive, label in ((winreg.HKEY_CURRENT_USER, "HKCU"), (winreg.HKEY_LOCAL_MACHINE, "HKLM")):
                try:
                    with winreg.OpenKey(hive, r"Software\Microsoft\Windows\CurrentVersion\Run") as k:
                        for i in range(winreg.QueryInfoKey(k)[1]):
                            n, val, _ = winreg.EnumValue(k, i)
                            items.append({"name": n, "command": val, "scope": label})
                except OSError:
                    continue
        else:
            auto = Path.home() / ".config" / "autostart"
            if auto.is_dir():
                items += [{"name": p.stem, "command": str(p), "scope": "user"} for p in auto.glob("*.desktop")]
        return items

    # ------------------------------------------------------------------ snapshots
    def snapshot(self, note: str = "") -> dict:
        ps = _psutil()
        inv = self.inventory()
        procs = {}
        for p in ps.process_iter(["name"]):
            n = p.info.get("name") or "?"
            procs[n] = procs.get(n, 0) + 1
        system = getattr(self.app, "system", None)
        services = {}
        if system is not None:
            try:
                services = {s["name"]: s.get("status") for s in system.service_list(limit=5000)["services"]}
            except Exception:
                pass
        data = {"note": note, "inventory": inv, "processes": procs, "services": services}
        cur = self.app.db.execute("INSERT INTO twin_snapshots(ts, data) VALUES(?,?)",
                                  (time.time(), json.dumps(data, ensure_ascii=False, default=str)))
        sid = cur.lastrowid
        self.app.events.emit("twin_snapshot", id=sid)
        return {"id": sid, "processes": sum(procs.values()), "apps": len(inv.get("apps", [])),
                "disks": inv["disks"], "note": note}

    def _load(self, sid):
        row = self.app.db.one("SELECT * FROM twin_snapshots WHERE id=?", (sid,))
        if not row:
            raise ValueError(f"no snapshot {sid}")
        return row["id"], row["ts"], json.loads(row["data"])

    def diff(self, a: int | None = None, b: int | None = None) -> dict:
        if a is None or b is None:
            ids = [r["id"] for r in self.app.db.query("SELECT id FROM twin_snapshots ORDER BY id DESC LIMIT 2")]
            if len(ids) < 2:
                return {"ok": False, "error": "need two snapshots (call twin_snapshot twice)"}
            b, a = ids[0], ids[1]
        (ia, ta, A), (ib, tb, B) = self._load(a), self._load(b)
        pa, pb = A["processes"], B["processes"]
        apps_a = {x["name"]: x.get("version") for x in A["inventory"].get("apps", [])}
        apps_b = {x["name"]: x.get("version") for x in B["inventory"].get("apps", [])}
        disk_a = {d["mount"]: d["free_gb"] for d in A["inventory"]["disks"]}
        tools_a, tools_b = A["inventory"].get("path_tools", {}), B["inventory"].get("path_tools", {})
        return {
            "from": ia, "to": ib, "seconds": round(tb - ta, 1),
            "processes_started": {n: pb[n] - pa.get(n, 0) for n in pb if pb[n] > pa.get(n, 0)},
            "processes_ended": {n: pa[n] - pb.get(n, 0) for n in pa if pa[n] > pb.get(n, 0)},
            "apps_added": sorted(set(apps_b) - set(apps_a)), "apps_removed": sorted(set(apps_a) - set(apps_b)),
            "apps_updated": {n: [apps_a[n], apps_b[n]] for n in apps_a.keys() & apps_b.keys() if apps_a[n] != apps_b[n]},
            "services_changed": {n: [A["services"].get(n), s] for n, s in B["services"].items() if A["services"].get(n) != s},
            "disk_free_change_gb": {d["mount"]: round(d["free_gb"] - disk_a.get(d["mount"], d["free_gb"]), 2)
                                    for d in B["inventory"]["disks"]},
            "path_tools_changed": {k: [tools_a.get(k), tools_b.get(k)] for k in set(tools_a) | set(tools_b)
                                   if tools_a.get(k) != tools_b.get(k)},
            "path_entries_added": [p for p in B["inventory"]["path_entries"] if p not in A["inventory"]["path_entries"]],
            "path_entries_removed": [p for p in A["inventory"]["path_entries"] if p not in B["inventory"]["path_entries"]],
        }

    # ------------------------------------------------------------------ impact prediction
    def predict_impact(self, action: dict) -> dict:
        kind = action.get("type") or action.get("kind")
        fn = {"delete_path": self._impact_delete, "kill_process": self._impact_kill, "stop_service": self._impact_service,
              "modify_path_env": self._impact_path, "uninstall_app": self._impact_uninstall,
              "install_app": self._impact_install, "run_command": self._impact_command}.get(kind)
        if fn is None:
            return {"ok": False, "error": "type must be delete_path|kill_process|stop_service|modify_path_env|"
                                          "uninstall_app|install_app|run_command"}
        res = fn(action)
        res["type"] = kind
        self.app.audit.record("impact_prediction", action=action, risk=res.get("risk"), notes=res.get("notes", [])[:10])
        return res

    def _impact_delete(self, a):
        ps = _psutil()
        p = Path(os.path.expanduser(a["path"]))
        notes, risk = [], "low"
        if not p.exists():
            return {"path": str(p), "exists": False, "risk": "none", "notes": ["path does not exist"]}
        files, size, truncated = 0, 0, False
        if p.is_file():
            files, size = 1, p.stat().st_size
        else:
            for root, dirs, fns in os.walk(p):
                for fn in fns:
                    files += 1
                    try:
                        size += os.path.getsize(os.path.join(root, fn))
                    except OSError:
                        pass
                if files > 50000:
                    truncated = True
                    break
        pa = assess_path(str(p), "delete", str(self.app.workspace), str(self.app.data_dir))
        if "destructive" in pa.categories or "privileged" in pa.categories:
            risk = "critical"
            notes.append("system/root/home location")
        np_ = norm_path(str(p))
        git_root = next((q for q in [p, *p.parents] if (q / ".git").exists()), None)
        git = None
        if git_root is not None:
            git = {"repo": str(git_root)}
            if shutil.which("git"):
                cp = run_internal(self.app, ["git", "-C", str(git_root), "status", "--porcelain"], 20)
                changes = [l for l in cp.stdout.splitlines() if l.strip()]
                git["uncommitted_changes"] = len(changes)
                if changes:
                    notes.append(f"git repo with {len(changes)} uncommitted change(s) - they would be lost")
                    risk = "high" if risk != "critical" else risk
        onedrive = [v for k, v in os.environ.items() if k.lower().startswith("onedrive") and v]
        if any(np_.lower().startswith(norm_path(v).lower()) for v in onedrive) or "onedrive" in np_.lower():
            notes.append("inside OneDrive: deletion is synced to the cloud and other devices")
            risk = "high" if risk == "low" else risk
        in_use = []
        for proc in ps.process_iter(["pid", "name", "exe", "cwd"]):
            try:
                for key in ("exe", "cwd"):
                    v = proc.info.get(key)
                    if v and norm_path(v).lower().startswith(np_.lower().rstrip("/") + ("/" if p.is_dir() else "")) or \
                            (v and norm_path(v).lower() == np_.lower()):
                        in_use.append({"pid": proc.info["pid"], "name": proc.info["name"], "via": key})
                        break
            except Exception:
                continue
        if in_use:
            notes.append(f"{len(in_use)} running process(es) use this location")
            risk = "high" if risk == "low" else risk
        projects = [r["name"] for r in self.app.db.query("SELECT name, path FROM projects")
                    if r["path"] and norm_path(r["path"]).lower().startswith(np_.lower())]
        if projects:
            notes.append(f"WONBA projects affected: {', '.join(projects)}")
        try:
            same_fs = os.stat(p).st_dev == os.stat(self.app.undo.trash).st_dev
        except OSError:
            same_fs = False
        if risk == "low" and (files > 1000 or size > 1 << 30):
            risk = "medium"
        return {"path": str(p), "exists": True, "kind": "dir" if p.is_dir() else "file", "files": files,
                "bytes": size, "count_truncated": truncated, "git": git, "in_use_by": in_use[:20],
                "projects": projects, "reversible": True, "undo_method": "quarantine (fast move)" if same_fs else "copy to WONBA trash (slow, other drive)",
                "risk": risk, "notes": notes, "categories": sorted(pa.categories)}

    def _impact_kill(self, a):
        ps = _psutil()
        procs = []
        if a.get("pid"):
            procs = [ps.Process(int(a["pid"]))]
        elif a.get("name"):
            procs = [p for p in ps.process_iter(["name"]) if (p.info["name"] or "").lower() == a["name"].lower()]
        if not procs:
            return {"risk": "none", "notes": ["no matching process"], "processes": []}
        out, risk, notes = [], "low", []
        services_by_pid = {}
        if os.name == "nt":
            for s in ps.win_service_iter():
                try:
                    d = s.as_dict()
                    if d.get("pid"):
                        services_by_pid.setdefault(d["pid"], []).append(d["name"])
                except Exception:
                    continue
        for p in procs:
            try:
                name = re.sub(r"\.exe$", "", p.name().lower())
                kids = [{"pid": c.pid, "name": c.name()} for c in p.children(recursive=True)]
            except ps.NoSuchProcess:
                continue
            crit = name in CRITICAL_PROCS or p.pid in (0, 1, 4) or p.pid == os.getpid()
            if crit:
                risk = "critical"
                notes.append(f"{name} ({p.pid}) is critical to the system/WONBA")
            if kids:
                notes.append(f"{name} ({p.pid}) has {len(kids)} child process(es) that will also stop")
                risk = "medium" if risk == "low" else risk
            if services_by_pid.get(p.pid):
                notes.append(f"hosts services: {', '.join(services_by_pid[p.pid])}")
                risk = "high" if risk in ("low", "medium") else risk
            out.append({"pid": p.pid, "name": name, "children": kids[:50], "critical": crit,
                        "services": services_by_pid.get(p.pid, [])})
        return {"processes": out, "risk": risk, "notes": notes or ["unsaved work in this program may be lost"]}

    def _impact_service(self, a):
        name, dependents, info = a["name"], [], {}
        if os.name == "nt":
            data = powershell_json(self.app, f"$s=Get-Service -Name '{name}' -ErrorAction Stop; [pscustomobject]@{{"
                                             f"Status=\"$($s.Status)\";StartType=\"$($s.StartType)\";"
                                             f"Dependents=@($s.DependentServices | ForEach-Object {{$_.Name}})}} | ConvertTo-Json")
            if data:
                dependents = data.get("Dependents") or []
                info = {"status": data.get("Status"), "start_type": data.get("StartType")}
        elif shutil.which("systemctl"):
            cp = run_internal(self.app, ["systemctl", "list-dependencies", "--reverse", "--plain", "--no-pager", name], 20)
            dependents = [l.strip() for l in cp.stdout.splitlines()[1:] if l.strip()]
        risk = "high" if dependents else "medium"
        return {"service": name, **info, "dependents": dependents, "risk": risk,
                "notes": [f"{len(dependents)} dependent service(s) will stop too"] if dependents else []}

    def _impact_path(self, a):
        cur = os.environ.get("PATH", "")
        entries = [e for e in cur.split(os.pathsep) if e]
        remove = [os.path.normcase(os.path.normpath(r)) for r in a.get("remove", [])]
        new_entries = [e for e in entries if os.path.normcase(os.path.normpath(e)) not in remove]
        adds = a.get("add", [])
        new_entries = (adds + new_entries) if a.get("prepend", True) else (new_entries + adds)
        new = os.pathsep.join(new_entries)
        cmds = list(dict.fromkeys(PATH_TOOLS + list(a.get("commands", []))))
        for d in adds:
            try:
                cmds += [f.name if os.name != "nt" else Path(f.name).stem for f in Path(d).iterdir()
                         if f.is_file() and (os.access(f, os.X_OK) or f.suffix.lower() in (".exe", ".cmd", ".bat"))][:200]
            except OSError:
                pass
        cmds = list(dict.fromkeys(cmds))
        before, after = which_map(cmds, cur), which_map(cmds, new)
        changes = {c: {"before": before[c], "after": after[c]} for c in cmds if before[c] != after[c]}
        lost = [c for c, v in changes.items() if v["after"] is None]
        gained = [c for c, v in changes.items() if v["before"] is None]
        shadowed = [c for c, v in changes.items() if v["before"] and v["after"]]
        notes = ([f"commands that stop working: {', '.join(lost)}"] if lost else []) + \
                ([f"new commands available: {', '.join(gained[:20])}"] if gained else []) + \
                ([f"commands resolving to a different program: {', '.join(shadowed)}"] if shadowed else [])
        return {"changes": changes, "lost": lost, "gained": gained, "shadowed": shadowed,
                "risk": "high" if lost else ("medium" if shadowed else "low"), "notes": notes, "new_path": new}

    def _impact_uninstall(self, a):
        name = a["name"].lower()
        apps = [x for x in self._installed_apps() if name in x["name"].lower()]
        notes, affected = [], []
        loc_list = [x["location"] for x in apps if x.get("location")]
        tools = which_map(PATH_TOOLS, os.environ.get("PATH", ""))
        lost_tools = [t for t, pth in tools.items() if pth and any(norm_path(pth).lower().startswith(norm_path(l).lower()) for l in loc_list)]
        lost_tools += [t for t in ("node", "npm", "python", "git", "blender", "code") if t in name and tools.get(t)]
        need = {"node": ("vite-site", "node-web"), "npm": ("vite-site", "node-web"), "python": ("python-cli",)}
        for r in self.app.db.query("SELECT name, kind FROM projects"):
            if any(r["kind"] in need.get(t, ()) for t in lost_tools):
                affected.append(r["name"])
        if lost_tools:
            notes.append(f"commands that would disappear: {', '.join(sorted(set(lost_tools)))}")
        if affected:
            notes.append(f"WONBA projects needing it: {', '.join(affected)}")
        if not apps and os.name == "nt":
            notes.append("no installed application matched")
        return {"apps": apps[:10], "tools_lost": sorted(set(lost_tools)), "projects": affected,
                "risk": "high" if affected or lost_tools else "medium", "notes": notes,
                "running": [p.info["name"] for p in _psutil().process_iter(["name", "exe"]) if p.info.get("exe") and
                            any(norm_path(p.info["exe"]).lower().startswith(norm_path(l).lower()) for l in loc_list)][:20]}

    def _impact_install(self, a):
        target = a.get("path") or (os.environ.get("ProgramFiles") if os.name == "nt" else str(Path.home()))
        need_mb = float(a.get("size_mb", 500))
        free_mb = shutil.disk_usage(target).free / 2**20
        existing = [x["name"] for x in self._installed_apps() if a.get("name", "").lower() in x["name"].lower()] if a.get("name") else []
        tool = shutil.which(a.get("name", "")) if a.get("name") else None
        notes = []
        if free_mb < need_mb * 1.2:
            notes.append(f"not enough disk space: {free_mb:.0f} MB free, ~{need_mb:.0f} MB needed")
        if existing or tool:
            notes.append(f"already present: {', '.join(existing) or tool}")
        return {"target": target, "free_mb": round(free_mb), "need_mb": need_mb, "already": existing or ([tool] if tool else []),
                "risk": "high" if free_mb < need_mb * 1.2 else "low", "notes": notes}

    def _impact_command(self, a):
        r = analyze_command(a["command"], a.get("cwd"), str(self.app.workspace), str(self.app.data_dir))
        lvl = r.level
        return {"categories": sorted(r.categories), "reasons": r.reasons, "targets": r.targets[:20],
                "risk": ["low", "low", "medium", "high", "critical", "blocked"][min(lvl, 5)], "notes": r.reasons}

    # ------------------------------------------------------------------ health
    def health(self) -> dict:
        ps = _psutil()
        findings = []

        def add(sev, area, msg, **data):
            findings.append({"severity": sev, "area": area, "message": msg, **({"data": data} if data else {})})

        cpu = ps.cpu_percent(interval=1.0)
        if cpu > 90:
            add("warning", "cpu", f"CPU usage {cpu}%")
        vm = ps.virtual_memory()
        if vm.percent > 90:
            add("critical" if vm.percent > 97 else "warning", "memory", f"memory usage {vm.percent}%")
        sw = ps.swap_memory()
        if sw.total and sw.percent > 80:
            add("warning", "memory", f"swap usage {sw.percent}%")
        for d in self._disks():
            if d["free_gb"] < 5 or d["used_pct"] > 90:
                add("critical" if d["free_gb"] < 1 else "warning", "disk", f"low space on {d['mount']}: {d['free_gb']} GB free",
                    mount=d["mount"])
        procs = []
        for p in ps.process_iter(["pid", "name", "status"]):
            try:
                if p.info["status"] == ps.STATUS_ZOMBIE:
                    procs.append(p.info["pid"])
            except Exception:
                continue
        if len(procs) > 5:
            add("info", "processes", f"{len(procs)} zombie processes")
        top = self.app.system.process_list(sort="cpu", limit=5)["processes"] if getattr(self.app, "system", None) else []
        hogs = [p for p in top if (p["cpu"] or 0) > 80]
        if hogs:
            add("warning", "cpu", "processes using a lot of CPU: " + ", ".join(f"{p['name']}({p['pid']}) {p['cpu']}%" for p in hogs))
        b = self._battery()
        if b and not b["plugged"] and b["percent"] < 15:
            add("warning", "battery", f"battery at {b['percent']}%")
        up_days = (time.time() - ps.boot_time()) / 86400
        if up_days > 30:
            add("info", "uptime", f"running for {up_days:.0f} days without restart")
        if os.name == "nt":
            ev = powershell_json(self.app, "$e=Get-WinEvent -FilterHashtable @{LogName='System';Level=1,2;"
                                           "StartTime=(Get-Date).AddDays(-1)} -MaxEvents 50 -ErrorAction SilentlyContinue;"
                                           " @($e | Select-Object -First 10 TimeCreated,ProviderName,Id,LevelDisplayName) | ConvertTo-Json", 90)
            if ev:
                ev = ev if isinstance(ev, list) else [ev]
                add("warning", "events", f"{len(ev)} critical/error System events in the last 24h", sample=ev[:5])
            try:
                stopped = [s.name() for s in ps.win_service_iter() if s.start_type() == "automatic" and s.status() == "stopped"]
                if stopped:
                    add("info", "services", f"{len(stopped)} automatic services are stopped (often normal for trigger-start)",
                        sample=stopped[:10])
            except Exception:
                pass
        tmp = Path(os.environ.get("TEMP") or "/tmp")
        try:
            tsize = sum(f.stat().st_size for f in tmp.rglob("*") if f.is_file()) if tmp.is_dir() else 0
            if tsize > 5 * 2**30:
                add("info", "disk", f"temporary folder uses {tsize / 2**30:.1f} GB")
        except Exception:
            pass
        status = "critical" if any(f["severity"] == "critical" for f in findings) else \
            "warning" if any(f["severity"] == "warning" for f in findings) else "ok"
        res = {"status": status, "cpu_pct": cpu, "memory_pct": vm.percent, "findings": findings, "ts": time.time()}
        self.app.events.emit("health_report", status=status, findings=len(findings))
        return res

    monitor = health

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        S = {"type": "string"}
        reg.register(Tool("system_inventory", "Hardware/software inventory of this computer (CPU, RAM, disks, GPU, "
                          "network, displays, PATH tools, installed apps).", {"type": "object", "properties": {"apps": {"type": "boolean"}}},
                          lambda a, c: self.inventory(a.get("apps", False)), group="system"))
        reg.register(Tool("twin_snapshot", "Save a snapshot of the computer state (for later diff).",
                          {"type": "object", "properties": {"note": S}}, lambda a, c: self.snapshot(a.get("note", "")), group="system"))
        reg.register(Tool("twin_diff", "Compare two snapshots (default: the last two).",
                          {"type": "object", "properties": {"a": {"type": "integer"}, "b": {"type": "integer"}}},
                          lambda a, c: self.diff(a.get("a"), a.get("b")), group="system"))
        reg.register(Tool("predict_impact", "Predict the effect of a change before doing it. action.type: delete_path{path} | "
                          "kill_process{pid|name} | stop_service{name} | modify_path_env{add[],remove[]} | uninstall_app{name} | "
                          "install_app{name,size_mb} | run_command{command}.",
                          {"type": "object", "properties": {"action": {"type": "object"}}, "required": ["action"]},
                          lambda a, c: self.predict_impact(a["action"]), group="system"))
        reg.register(Tool("health_check", "Check computer health (CPU, memory, disk, processes, events) and report problems.",
                          {"type": "object", "properties": {}}, lambda a, c: self.health(), group="system"))
