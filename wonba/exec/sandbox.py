"""Isolation helpers: secret-free environments, POSIX rlimits, Windows Job Objects, Windows Sandbox, bubblewrap."""
from __future__ import annotations

import ctypes
import os
import re
import shutil
import subprocess
import sys
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from ..core.redact import redact

SECRET_ENV_RX = re.compile(
    r"(?i)(token|secret|passw|pwd$|api[_-]?key|apikey|credential|private[_-]?key|session[_-]?(key|id)|cookie|_pat$"
    r"|^aws_|^azure_|^arm_client|^gcp_|^google_application_credentials|^gh_|^github_|^gitlab_|^openai|^anthropic"
    r"|^hf_|^huggingface|^npm_token|^npm_config__auth|^pypi|^twine_|^ssh_auth_sock|^gpg_|^docker_auth|^vault_|^kube)")
KEEP_ENV = {
    "PATH", "PATHEXT", "SYSTEMROOT", "SYSTEMDRIVE", "WINDIR", "COMSPEC", "TEMP", "TMP", "TMPDIR", "HOME",
    "USERPROFILE", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES", "PROGRAMFILES(X86)", "PROGRAMW6432",
    "COMMONPROGRAMFILES", "COMMONPROGRAMFILES(X86)", "PUBLIC", "USERNAME", "USER", "LOGNAME", "LANG", "LANGUAGE",
    "LC_ALL", "LC_CTYPE", "TERM", "SHELL", "PWD", "TZ", "NUMBER_OF_PROCESSORS", "PROCESSOR_ARCHITECTURE", "OS",
    "HOSTNAME", "COMPUTERNAME", "XDG_RUNTIME_DIR", "DISPLAY", "WAYLAND_DISPLAY", "XAUTHORITY", "PYTHONIOENCODING",
    "SSL_CERT_FILE", "SSL_CERT_DIR", "REQUESTS_CA_BUNDLE", "NODE_EXTRA_CA_CERTS", "CURL_CA_BUNDLE", "PIP_CERT",
    "GIT_SSL_CAINFO", "HTTP_PROXY", "HTTPS_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "no_proxy",
    "PSMODULEPATH", "DRIVERDATA", "ALLUSERSPROFILE", "HOMEDRIVE", "HOMEPATH", "SESSIONNAME", "VIRTUAL_ENV",
}


def scrub_env(env: dict | None = None, keep: tuple = ()) -> tuple[dict, list]:
    """Return (clean_env, removed_names): drop variables whose name or value looks like a secret."""
    src = dict(os.environ if env is None else env)
    keep_up = {k.upper() for k in KEEP_ENV} | {k.upper() for k in keep}
    out, removed = {}, []
    for k, v in src.items():
        if k.upper() in keep_up:
            out[k] = v
            continue
        if SECRET_ENV_RX.search(k) or (isinstance(v, str) and len(v) >= 16 and redact(v)[1] > 0):
            removed.append(k)
            continue
        out[k] = v
    return out, sorted(removed)


@dataclass
class SandboxPolicy:
    level: str = "restricted"     # none | restricted | isolated
    memory_mb: int = 4096         # address-space limit (POSIX: RLIMIT_DATA) / process memory (Windows job)
    cpu_seconds: int = 1800       # POSIX RLIMIT_CPU (foreground commands only)
    file_mb: int = 2048           # max size of a single written file (POSIX)
    max_processes: int = 0        # Windows job active-process limit (0 = unlimited)
    network: bool = True          # only enforceable at level 'isolated'
    ui_restrict: bool = False     # Windows job UI restrictions (clipboard, shutdown, system params)

    @classmethod
    def from_settings(cls, settings, level: str | None = None) -> "SandboxPolicy":
        s = settings.get("sandbox", {}) if settings else {}
        lvl = level or s.get("level", "restricted")
        return cls(level=lvl, memory_mb=int(s.get("memory_mb", 4096)), cpu_seconds=int(s.get("cpu_seconds", 1800)),
                   file_mb=int(s.get("file_mb", 2048)), ui_restrict=lvl != "none")


# ------------------------------------------------------------------ POSIX
def posix_limits(policy: SandboxPolicy, cpu: bool = True):
    """Build (and pre-import for) a preexec-safe function that applies rlimits in the child."""
    if os.name == "nt" or policy.level == "none":
        return None
    import resource  # imported in the parent: the child must not import anything
    limits = []
    if policy.memory_mb:
        # RLIMIT_DATA (not RLIMIT_AS): V8/Go reserve huge virtual ranges that RLIMIT_AS would reject.
        limits.append((resource.RLIMIT_DATA, policy.memory_mb * 1024 * 1024))
    if cpu and policy.cpu_seconds:
        limits.append((resource.RLIMIT_CPU, policy.cpu_seconds))
    if policy.file_mb:
        limits.append((resource.RLIMIT_FSIZE, policy.file_mb * 1024 * 1024))
    limits.append((resource.RLIMIT_CORE, 0))
    current = {res: resource.getrlimit(res) for res, _ in limits}
    inf = resource.RLIM_INFINITY
    plan = []
    for res, val in limits:
        soft, hard = current[res]
        if hard != inf:
            val = min(val, hard)
        plan.append((res, val, hard if hard != inf else val))
    setrlimit = resource.setrlimit

    def apply():
        for res, soft, hard in plan:
            try:
                setrlimit(res, (soft, hard))
            except (ValueError, OSError):
                pass
    return apply


def bwrap_available() -> bool:
    return os.name != "nt" and shutil.which("bwrap") is not None


def bwrap_argv(argv: list, workdir: str, network: bool = False) -> list:
    """Wrap argv with bubblewrap: read-only system, writable workdir only, optional network namespace."""
    pre = ["bwrap", "--ro-bind", "/", "/", "--dev", "/dev", "--proc", "/proc", "--tmpfs", "/tmp",
           "--bind", workdir, workdir, "--chdir", workdir, "--die-with-parent", "--unshare-pid", "--new-session"]
    if not network:
        pre.append("--unshare-net")
    return pre + ["--"] + list(argv)


# ------------------------------------------------------------------ Windows Job Objects (ctypes)
JOB_OBJECT_LIMIT_ACTIVE_PROCESS = 0x00000008
JOB_OBJECT_LIMIT_PROCESS_MEMORY = 0x00000100
JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION = 0x00000400
JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE = 0x00002000
UILIMIT = {"HANDLES": 0x1, "READCLIPBOARD": 0x2, "WRITECLIPBOARD": 0x4, "SYSTEMPARAMETERS": 0x8,
           "DISPLAYSETTINGS": 0x10, "GLOBALATOMS": 0x20, "DESKTOP": 0x40, "EXITWINDOWS": 0x80}
CREATE_SUSPENDED = 0x00000004
CREATE_NEW_PROCESS_GROUP = 0x00000200
CREATE_NO_WINDOW = 0x08000000
_DWORD, _SIZE = ctypes.c_uint32, ctypes.c_size_t


class IO_COUNTERS(ctypes.Structure):
    _fields_ = [(n, ctypes.c_uint64) for n in ("ReadOperationCount", "WriteOperationCount", "OtherOperationCount",
                                                "ReadTransferCount", "WriteTransferCount", "OtherTransferCount")]


class JOBOBJECT_BASIC_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("PerProcessUserTimeLimit", ctypes.c_int64), ("PerJobUserTimeLimit", ctypes.c_int64),
                ("LimitFlags", _DWORD), ("MinimumWorkingSetSize", _SIZE), ("MaximumWorkingSetSize", _SIZE),
                ("ActiveProcessLimit", _DWORD), ("Affinity", _SIZE), ("PriorityClass", _DWORD),
                ("SchedulingClass", _DWORD)]


class JOBOBJECT_EXTENDED_LIMIT_INFORMATION(ctypes.Structure):
    _fields_ = [("BasicLimitInformation", JOBOBJECT_BASIC_LIMIT_INFORMATION), ("IoInfo", IO_COUNTERS),
                ("ProcessMemoryLimit", _SIZE), ("JobMemoryLimit", _SIZE), ("PeakProcessMemoryUsed", _SIZE),
                ("PeakJobMemoryUsed", _SIZE)]


class JOBOBJECT_BASIC_UI_RESTRICTIONS(ctypes.Structure):
    _fields_ = [("UIRestrictionsClass", _DWORD)]


class WindowsJob:
    """Kill-on-close job object; every process assigned (and its children) dies with the job."""

    def __init__(self, memory_mb: int = 0, active_processes: int = 0, ui_restrict: bool = False):
        if os.name != "nt":
            raise OSError("Job Objects are Windows-only")
        k32 = ctypes.WinDLL("kernel32", use_last_error=True)
        self.k32 = k32
        k32.CreateJobObjectW.restype = ctypes.c_void_p
        k32.CreateJobObjectW.argtypes = [ctypes.c_void_p, ctypes.c_wchar_p]
        k32.SetInformationJobObject.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_void_p, _DWORD]
        k32.AssignProcessToJobObject.argtypes = [ctypes.c_void_p, ctypes.c_void_p]
        k32.TerminateJobObject.argtypes = [ctypes.c_void_p, ctypes.c_uint]
        k32.OpenProcess.restype = ctypes.c_void_p
        k32.OpenProcess.argtypes = [_DWORD, ctypes.c_int, _DWORD]
        k32.CloseHandle.argtypes = [ctypes.c_void_p]
        self.handle = k32.CreateJobObjectW(None, None)
        if not self.handle:
            raise ctypes.WinError(ctypes.get_last_error())
        info = JOBOBJECT_EXTENDED_LIMIT_INFORMATION()
        flags = JOB_OBJECT_LIMIT_KILL_ON_JOB_CLOSE | JOB_OBJECT_LIMIT_DIE_ON_UNHANDLED_EXCEPTION
        if memory_mb:
            flags |= JOB_OBJECT_LIMIT_PROCESS_MEMORY
            info.ProcessMemoryLimit = memory_mb * 1024 * 1024
        if active_processes:
            flags |= JOB_OBJECT_LIMIT_ACTIVE_PROCESS
            info.BasicLimitInformation.ActiveProcessLimit = active_processes
        info.BasicLimitInformation.LimitFlags = flags
        if not k32.SetInformationJobObject(self.handle, 9, ctypes.byref(info), ctypes.sizeof(info)):
            raise ctypes.WinError(ctypes.get_last_error())
        if ui_restrict:
            ui = JOBOBJECT_BASIC_UI_RESTRICTIONS(sum(UILIMIT[k] for k in (
                "READCLIPBOARD", "WRITECLIPBOARD", "SYSTEMPARAMETERS", "DISPLAYSETTINGS", "EXITWINDOWS", "GLOBALATOMS")))
            k32.SetInformationJobObject(self.handle, 4, ctypes.byref(ui), ctypes.sizeof(ui))

    def assign_handle(self, process_handle) -> bool:
        return bool(self.k32.AssignProcessToJobObject(self.handle, ctypes.c_void_p(int(process_handle))))

    def assign_pid(self, pid: int) -> bool:
        h = self.k32.OpenProcess(0x0100 | 0x0001, 0, pid)    # PROCESS_SET_QUOTA | PROCESS_TERMINATE
        if not h:
            return False
        try:
            return self.assign_handle(h)
        finally:
            self.k32.CloseHandle(h)

    def terminate(self, code: int = 1):
        if self.handle:
            self.k32.TerminateJobObject(self.handle, code)

    def close(self):
        if self.handle:
            self.k32.CloseHandle(self.handle)     # KILL_ON_JOB_CLOSE ends every process in the job
            self.handle = None


def resume_process(process_handle) -> bool:
    """Resume a process created with CREATE_SUSPENDED (after it was placed in a job)."""
    ntdll = ctypes.WinDLL("ntdll")
    ntdll.NtResumeProcess.argtypes = [ctypes.c_void_p]
    return ntdll.NtResumeProcess(ctypes.c_void_p(int(process_handle))) == 0


# ------------------------------------------------------------------ Windows Sandbox (full VM isolation)
def windows_sandbox_exe() -> Path:
    return Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsSandbox.exe"


def windows_sandbox_available() -> bool:
    return os.name == "nt" and windows_sandbox_exe().exists()


def build_wsb(project_dir: str, ctl_dir: str, networking: bool = False, memory_mb: int = 4096,
              python_dir: str | None = None) -> str:
    from xml.sax.saxutils import escape as e
    maps = [(project_dir, r"C:\wonba\project", True), (ctl_dir, r"C:\wonba\ctl", False)]
    if python_dir:
        maps.append((python_dir, r"C:\wonba\python", True))
    mapped = "".join(f"<MappedFolder><HostFolder>{e(h)}</HostFolder><SandboxFolder>{s}</SandboxFolder>"
                     f"<ReadOnly>{'true' if ro else 'false'}</ReadOnly></MappedFolder>" for h, s, ro in maps)
    return ("<Configuration><VGpu>Disable</VGpu>"
            f"<Networking>{'Enable' if networking else 'Disable'}</Networking>"
            f"<MappedFolders>{mapped}</MappedFolders>"
            "<LogonCommand><Command>cmd.exe /c C:\\wonba\\ctl\\run.cmd</Command></LogonCommand>"
            "<ClipboardRedirection>Disable</ClipboardRedirection><PrinterRedirection>Disable</PrinterRedirection>"
            "<AudioInput>Disable</AudioInput><VideoInput>Disable</VideoInput><ProtectedClient>Enable</ProtectedClient>"
            f"<MemoryInMB>{int(memory_mb)}</MemoryInMB></Configuration>")


def run_in_windows_sandbox(project_dir: str, command: str, work_root: str, timeout: float = 1800,
                           networking: bool = False, map_python: bool = True, stop_event=None) -> dict:
    """Copy the (read-only mapped) project into a disposable Windows Sandbox VM, run `command`, collect the log."""
    if not windows_sandbox_available():
        return {"ok": False, "error": "Windows Sandbox is not enabled (Windows Pro/Enterprise feature 'Containers-DisposableClientVM')"}
    ctl = Path(work_root) / ("wsb-" + uuid.uuid4().hex[:8])
    ctl.mkdir(parents=True)
    py = str(Path(sys.base_prefix)) if map_python else None
    (ctl / "run.cmd").write_text(
        "@echo off\r\nchcp 65001 >nul\r\nset PATH=C:\\wonba\\python;C:\\wonba\\python\\Scripts;%PATH%\r\n"
        "xcopy /e /i /q /y C:\\wonba\\project C:\\work >nul\r\ncd /d C:\\work\r\n"
        f"call C:\\wonba\\ctl\\task.cmd > C:\\wonba\\ctl\\output.log 2>&1\r\n"
        "echo %ERRORLEVEL% > C:\\wonba\\ctl\\exitcode.txt\r\nshutdown /s /t 0\r\n", encoding="utf-8")
    (ctl / "task.cmd").write_text("@echo off\r\n" + command + "\r\n", encoding="utf-8")
    wsb = ctl / "wonba.wsb"
    wsb.write_text(build_wsb(project_dir, str(ctl), networking, python_dir=py), encoding="utf-8")
    subprocess.Popen([str(windows_sandbox_exe()), str(wsb)])
    deadline, status = time.time() + timeout, "timeout"
    while time.time() < deadline:
        if stop_event is not None and stop_event.is_set():
            status = "killed"
            break
        if (ctl / "exitcode.txt").exists():
            status = "exited"
            break
        time.sleep(1)
    if status != "exited":
        for exe in ("WindowsSandboxClient.exe", "WindowsSandbox.exe", "WindowsSandboxRemoteSession.exe"):
            subprocess.run(["taskkill", "/IM", exe, "/F"], capture_output=True)
    out = (ctl / "output.log").read_text(encoding="utf-8", errors="replace") if (ctl / "output.log").exists() else ""
    code = None
    if status == "exited":
        try:
            code = int((ctl / "exitcode.txt").read_text().strip() or "1")
        except ValueError:
            code = 1
    return {"ok": status == "exited" and code == 0, "status": status, "exit_code": code, "output": out,
            "ctl_dir": str(ctl)}
