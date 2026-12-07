"""Live execution engine: real processes on a PTY (POSIX), ConPTY (Windows), pipes, or in-process Python (iOS).

Honesty rule: `term_output` events carry only text decoded from the process's own output. WONBA's annotations
(command line, cwd, backend, exit code) travel separately in `term_start` / `term_exit`.
"""
from __future__ import annotations

import codecs
import os
import re
import shutil
import signal
import subprocess
import sys
import threading
import time
import uuid
from pathlib import Path

from ..agent.tools import Tool
from ..core.risk import Assessment, analyze_command, norm_path
from . import sandbox as sbx

IS_WIN = os.name == "nt"
if not IS_WIN:
    import fcntl
    import select
    import struct
    import termios

MAX_MEM = 2_000_000          # characters of output kept in memory per session
TAIL = 20_000                # characters returned by run()
PS_PREFIX = ("$ProgressPreference='SilentlyContinue';[Console]::OutputEncoding=[System.Text.Encoding]::UTF8;"
             "$OutputEncoding=[System.Text.Encoding]::UTF8;")
# A PowerShell command runs as a visible, readable .ps1 file next to its log (never -EncodedCommand), under the
# RemoteSigned policy for that one process (never Bypass, and a stricter policy set by an administrator still wins).
# The last line keeps -Command's exit status: a failed last command ends the script with an error code.
PS_EXIT = "if (-not $?) { if ($LASTEXITCODE) { exit $LASTEXITCODE } else { exit 1 } }"
PS_POLICY = "RemoteSigned"
ANSI_RX = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)|\x1b[PX^_][^\x1b]*\x1b\\"
                     r"|\x1b[@-Z\\-_]|[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
SHELLS = ["auto", "powershell", "cmd", "bash", "sh", "python"]


def clean_output(text: str) -> str:
    """Strip ANSI escapes and collapse carriage-return progress lines (what a person would finally see)."""
    text = ANSI_RX.sub("", text.replace("\r\n", "\n"))
    out = []
    for line in text.split("\n"):
        if "\r" in line:
            parts = [p for p in line.split("\r") if p]
            line = parts[-1] if parts else ""
        out.append(line)
    return "\n".join(out)


def _within(child: str, parent: str) -> bool:
    c, p = norm_path(child).rstrip("/").lower(), norm_path(parent).rstrip("/").lower()
    return c == p or c.startswith(p + "/")


def _python_exe() -> str:
    if not getattr(sys, "frozen", False) and sys.executable:
        return sys.executable
    return shutil.which("python") or shutil.which("py") or shutil.which("python3") or "python"


def _git_bash() -> str | None:
    found = shutil.which("bash")
    if found and "system32" not in found.lower():
        return found
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("LOCALAPPDATA", "") + r"\Programs"):
        cand = Path(base) / "Git" / "bin" / "bash.exe"
        if cand.exists():
            return str(cand)
    return None


def _winpty_available() -> bool:
    try:
        import winpty  # noqa: F401
        return True
    except Exception:
        return False


def _descendants(pid: int) -> list:
    try:
        import psutil
        return psutil.Process(pid).children(recursive=True)
    except Exception:
        return []


class Session:
    def __init__(self, kind, command, shell, cwd, title, task_id, log_dir: Path):
        self.id = uuid.uuid4().hex[:10]
        self.command_id = uuid.uuid4().hex[:12]
        self.kind, self.command, self.shell, self.cwd = kind, command, shell, cwd
        self.title, self.task_id = title or (command[:60] if command else shell), task_id
        self.backend, self.pid, self.launcher, self.sandbox = "", None, "", "none"
        self.status, self.exit_code, self.kill_reason = "starting", None, ""
        self.started, self.ended, self.deadline = time.time(), None, None
        self._mem, self._mem_len, self.base, self.offset = [], 0, 0, 0
        self._pending, self._pending_off = [], 0
        self.lock, self.emit_lock = threading.Lock(), threading.Lock()
        self.done, self.reader_done, self.stop_flag = threading.Event(), threading.Event(), threading.Event()
        self._go = threading.Event()        # set once term_start was emitted; readers wait for it
        self.closing_at = None
        self.proc = self.fd = self.pty = self.job = None
        self.input_line = ""
        self.removed_env = []
        self.log_path = log_dir / f"{self.command_id}.log"
        self._log = open(self.log_path, "a", encoding="utf-8", newline="")

    def append(self, text: str):
        if not text:
            return
        with self.lock:
            if not self._pending:
                self._pending_off = self.offset
            self._pending.append(text)
            self._mem.append(text)
            self._mem_len += len(text)
            self.offset += len(text)
            if self._mem_len > MAX_MEM:
                joined = "".join(self._mem)
                cut = len(joined) - MAX_MEM // 2
                self._mem, self._mem_len, self.base = [joined[cut:]], len(joined) - cut, self.base + cut
            try:
                self._log.write(text)
                self._log.flush()
            except Exception:
                pass

    def take_pending(self):
        with self.lock:
            if not self._pending:
                return None
            data, off = "".join(self._pending), self._pending_off
            self._pending = []
            return data, off

    def text_from(self, offset: int):
        with self.lock:
            joined = "".join(self._mem)
            self._mem = [joined] if joined else []
            start = max(offset, self.base) - self.base
            return joined[start:], self.offset, offset < self.base

    def tail(self, n: int = TAIL) -> str:
        with self.lock:
            return "".join(self._mem)[-n:]

    def close_log(self):
        try:
            self._log.close()
        except Exception:
            pass

    def summary(self) -> dict:
        end = self.ended or time.time()
        return {"session_id": self.id, "command_id": self.command_id, "kind": self.kind, "command": self.command,
                "shell": self.shell, "cwd": self.cwd, "title": self.title, "task_id": self.task_id,
                "backend": self.backend, "pid": self.pid, "status": self.status, "exit_code": self.exit_code,
                "started": self.started, "ended": self.ended, "duration": round(end - self.started, 3),
                "output_path": str(self.log_path), "output_chars": self.offset, "sandbox": self.sandbox,
                "kill_reason": self.kill_reason}


class TerminalManager:
    def __init__(self, app):
        self.app = app
        self._sessions: dict[str, Session] = {}
        self._lock = threading.Lock()
        self._wake = threading.Event()
        self._threads_started = False
        self.log_dir = app.settings.sub("terminal")

    # ------------------------------------------------------------------ public API
    def run(self, command: str, shell: str = "auto", cwd: str | None = None, timeout: float | None = None,
            env: dict | None = None, task_id: str = "", title: str = "", background: bool = False,
            preapproved: bool = False, sandbox: str | None = None) -> dict:
        """Run a real command. Returns when it ends (or at once with status 'running' when background=True).
        Unless preapproved, the command is risk-analysed and approved per policy (status 'denied' if refused)."""
        if not command or not str(command).strip():
            return {"ok": False, "status": "invalid", "error": "empty command"}
        if self.app.stop.stopped:
            return {"ok": False, "status": "stopped", "error": "emergency stop is active"}
        try:
            cwd = self._resolve_cwd(cwd)
        except FileNotFoundError as e:
            return {"ok": False, "status": "invalid", "error": str(e)}
        if not preapproved:
            a = self.assess_command(command, shell, cwd)
            try:
                self.app.guard("run_command", a, f"[{shell}] {command}", {"command": command, "cwd": cwd,
                                                                         "shell": shell}, task_id)
            except PermissionError as e:
                return {"ok": False, "status": "denied", "error": str(e), "command": command}
        if timeout is None and not background:
            timeout = float(self.app.settings.get("terminal.default_timeout", 900))
        try:
            s = self._spawn("command", command, shell, cwd, env, title, task_id, timeout, sandbox, background)
        except (FileNotFoundError, ValueError, OSError) as e:
            return {"ok": False, "status": "failed_to_start", "error": f"{type(e).__name__}: {e}", "command": command}
        if background:
            return {"ok": True, **s.summary(), "output": ""}
        while not s.done.wait(0.2):
            pass
        return self._result(s)

    def open_shell(self, shell: str = "auto", cwd: str | None = None) -> dict:
        """Start an interactive, real shell the user can type into (UI terminal tab)."""
        cwd = self._resolve_cwd(cwd)
        s = self._spawn("shell", "", shell, cwd, None, f"{shell} shell", "", None, "none", True, interactive=True)
        return {"ok": True, **s.summary()}

    def write(self, session_id: str, data: str) -> dict:
        s = self._sessions.get(session_id)
        if s is None or s.done.is_set():
            return {"ok": False, "error": "no running session"}
        raw = data.encode("utf-8")
        if s.backend == "pty":
            os.write(s.fd, raw)
        elif s.backend == "conpty":
            s.pty.write(data)
        elif s.backend == "pipes" and s.proc and s.proc.stdin:
            s.proc.stdin.write(raw)
            s.proc.stdin.flush()
        else:
            return {"ok": False, "error": f"backend {s.backend} does not accept input"}
        for ch in data:
            if ch in "\r\n":
                if s.input_line.strip():
                    self.app.audit.record("terminal_input", session_id=s.id, line=s.input_line)
                s.input_line = ""
            elif ch in "\x7f\b":
                s.input_line = s.input_line[:-1]
            elif ch >= " ":
                s.input_line += ch
        return {"ok": True}

    def resize(self, session_id: str, cols: int, rows: int) -> dict:
        s = self._sessions.get(session_id)
        if s is None or s.done.is_set():
            return {"ok": False, "error": "no running session"}
        if s.backend == "pty":
            _set_winsize(s.fd, rows, cols)
        elif s.backend == "conpty":
            s.pty.setwinsize(rows, cols)
        return {"ok": True}

    def kill(self, session_id: str, reason: str = "user") -> dict:
        s = self._sessions.get(session_id)
        if s is None:
            return {"ok": False, "error": "unknown session"}
        self._kill(s, reason)
        s.done.wait(8)
        return {"ok": s.done.is_set(), **s.summary()}

    def kill_all(self, reason: str = "stop"):
        for s in list(self._sessions.values()):
            if not s.done.is_set():
                self._kill(s, reason)

    def on_stop(self, reason):
        self.kill_all(f"emergency stop ({reason})")
        end = time.time() + 3.0                       # give kills a moment so callers see final states
        for s in list(self._sessions.values()):
            s.done.wait(max(0.0, end - time.time()))

    def sessions(self) -> list:
        return [s.summary() for s in sorted(self._sessions.values(), key=lambda x: x.started)]

    sessions_list = sessions

    def get(self, session_id: str):
        return self._sessions.get(session_id)

    def read(self, session_id: str, offset: int = 0) -> dict:
        s = self._sessions.get(session_id)
        if s is None:
            return {"ok": False, "error": "unknown session"}
        data, new_off, truncated = s.text_from(int(offset or 0))
        return {"ok": True, "data": data, "offset": new_off, "truncated": truncated, "status": s.status,
                "exit_code": s.exit_code}

    def wait(self, session_id: str, timeout: float | None = None) -> dict:
        s = self._sessions.get(session_id)
        if s is None:
            return {"ok": False, "error": "unknown session"}
        s.done.wait(timeout)
        return self._result(s)

    def history(self, limit: int = 50) -> list:
        return self.app.db.query("SELECT * FROM commands ORDER BY started DESC LIMIT ?", (int(limit),))

    def assess_command(self, command: str, shell: str, cwd: str) -> Assessment:
        ws, dd = str(self.app.workspace), str(self.app.data_dir)
        if shell == "python":
            a = Assessment({"execute"}, ["runs Python code"])
            scan = analyze_command(command, cwd, ws, dd)
            for cat in scan.categories & {"credential", "destructive", "security_tamper", "network_send", "publish",
                                          "download", "persistence", "privileged", "system_change", "obfuscated"}:
                a.add(cat, "; ".join(scan.reasons))
        else:
            a = analyze_command(command, cwd, ws, dd)
        if not _within(cwd, ws) and not a.only_read:
            a.add("write_outside", f"runs outside the isolated workspace ({cwd})")
        return a

    # ------------------------------------------------------------------ spawning
    def _resolve_cwd(self, cwd) -> str:
        ws = Path(self.app.workspace)
        if not cwd:
            return str(ws)
        p = Path(os.path.expandvars(os.path.expanduser(str(cwd))))
        if not p.is_absolute():
            p = ws / p
        if not p.is_dir():
            raise FileNotFoundError(f"working folder does not exist: {p}")
        return str(p.resolve())

    def _ensure_threads(self):
        if not self._threads_started:
            self._threads_started = True
            threading.Thread(target=self._flush_loop, daemon=True, name="wonba-term-flush").start()

    def _spawn(self, kind, command, shell, cwd, env, title, task_id, timeout, sandbox, background,
               interactive=False) -> Session:
        self._ensure_threads()
        shell = (shell or "auto").lower()
        if shell not in SHELLS:
            raise ValueError(f"unknown shell '{shell}' (use one of {SHELLS})")
        cols, rows = int(self.app.settings.get("terminal.cols", 120)), int(self.app.settings.get("terminal.rows", 32))
        policy = sbx.SandboxPolicy.from_settings(self.app.settings, sandbox)
        penv = dict(os.environ)
        removed = []
        if policy.level != "none":
            penv, removed = sbx.scrub_env(penv)
        penv.update(env or {})
        penv.update(TERM="xterm-256color", COLUMNS=str(cols), LINES=str(rows), PYTHONIOENCODING="utf-8",
                    PYTHONUNBUFFERED="1")
        if not IS_WIN and not penv.get("LANG"):
            penv["LANG"] = "C.UTF-8"
        s = Session(kind, command, shell, cwd, title, task_id, self.log_dir)
        s.sandbox, s.removed_env = policy.level, removed
        with self._lock:
            self._sessions[s.id] = s
            if len(self._sessions) > 300:
                for old in sorted(self._sessions.values(), key=lambda x: x.started)[:50]:
                    if old.done.is_set():
                        self._sessions.pop(old.id, None)
        try:
            no_spawn = self.app.platform == "ios" and not self.app.caps.can_spawn
            if no_spawn or (shell == "python" and self.app.platform == "ios"):
                if shell not in ("python",):
                    raise OSError("this device cannot start processes; only Python runs (in-process)")
                self._start_inproc(s, command, timeout)
            else:
                argv = self._launcher(command, shell, interactive, s)
                if policy.level == "isolated" and sbx.bwrap_available():
                    argv = sbx.bwrap_argv(argv, cwd, network=policy.network and not self.app.offline)
                s.launcher = " ".join(argv)[:500]
                if IS_WIN and _winpty_available():
                    self._start_conpty(s, argv, cwd, penv, rows, cols, policy)
                elif not IS_WIN and self.app.caps.pty == "posix" and self.app.platform != "ios":
                    self._start_pty(s, argv, cwd, penv, rows, cols, policy, background or interactive)
                else:
                    self._start_pipes(s, argv, cwd, penv, policy, background or interactive)
        except BaseException:
            s.status = "failed_to_start"
            s.close_log()
            with self._lock:
                self._sessions.pop(s.id, None)
            raise
        s.status = "running"
        if timeout:
            s.deadline = time.time() + float(timeout)
        now = time.time()
        self.app.db.execute(
            "INSERT INTO commands(id,session_id,task_id,command,shell,cwd,backend,pid,started,status,output_path,title)"
            " VALUES(?,?,?,?,?,?,?,?,?,?,?,?)",
            (s.command_id, s.id, task_id, command, shell, cwd, s.backend, s.pid, now, "running", str(s.log_path),
             s.title))
        self.app.audit.record("command_start", command_id=s.command_id, session_id=s.id, task_id=task_id, kind=kind,
                              command=command, shell=shell, cwd=cwd, backend=s.backend, pid=s.pid,
                              sandbox=s.sandbox, env_removed=removed)
        self.app.events.emit("term_start", session_id=s.id, command_id=s.command_id, kind=kind, command=command,
                             shell=shell, cwd=cwd, pid=s.pid, backend=s.backend, title=s.title, task_id=task_id,
                             sandbox=s.sandbox, launcher=s.launcher)
        s._go.set()
        return s

    def _launcher(self, command, shell, interactive, s: Session) -> list:
        if shell == "python":
            return [_python_exe(), "-i"] if interactive else [_python_exe(), "-u", "-c", command]
        if IS_WIN:
            if shell in ("auto", "powershell"):
                exe = shutil.which("pwsh") or shutil.which("powershell") or "powershell.exe"
                if interactive:
                    return [exe, "-NoLogo", "-NoExit", "-ExecutionPolicy", PS_POLICY, "-Command", PS_PREFIX]
                script = self.log_dir / f"{s.command_id}.ps1"
                script.write_text(PS_PREFIX + "\n" + command + "\n" + PS_EXIT + "\n", encoding="utf-8-sig")
                return [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", PS_POLICY, "-File", str(script)]
            if shell == "cmd":
                if interactive:
                    return ["cmd.exe", "/k", "chcp 65001>nul"]
                bat = self.log_dir / f"{s.command_id}.cmd"
                bat.write_text("@echo off\r\nchcp 65001>nul\r\n" + command + "\r\n", encoding="utf-8")
                return ["cmd.exe", "/d", "/c", str(bat)]
            bash = _git_bash()
            if not bash:
                raise FileNotFoundError("bash not found (install Git for Windows)")
            return [bash, "-i"] if interactive else [bash, "-lc", command]
        if shell == "cmd":
            raise FileNotFoundError("cmd.exe exists only on Windows")
        if shell == "powershell":
            exe = shutil.which("pwsh")
            if not exe:
                raise FileNotFoundError("PowerShell (pwsh) is not installed")
            return [exe, "-NoLogo"] if interactive else [exe, "-NoLogo", "-NoProfile", "-NonInteractive", "-Command",
                                                         command]
        exe = shutil.which("bash") if shell in ("auto", "bash") else None
        exe = exe or shutil.which("sh") or "/bin/sh"
        return [exe, "-i"] if interactive else [exe, "-c", command]

    # ---- POSIX pseudo-terminal
    def _start_pty(self, s, argv, cwd, env, rows, cols, policy, long_running):
        master, slave = os.openpty()
        _set_winsize(slave, rows, cols)
        limits = sbx.posix_limits(policy, cpu=not long_running)
        ioctl, tiocsctty = fcntl.ioctl, termios.TIOCSCTTY

        def preexec():          # runs in the child after setsid(): only pre-imported C calls
            try:
                ioctl(0, tiocsctty, 0)
            except OSError:
                pass
            if limits:
                limits()
        try:
            s.proc = subprocess.Popen(argv, stdin=slave, stdout=slave, stderr=slave, cwd=cwd, env=env,
                                      start_new_session=True, preexec_fn=preexec, close_fds=True)
        finally:
            os.close(slave)
        s.fd, s.pid, s.backend = master, s.proc.pid, "pty"
        threading.Thread(target=self._read_fd, args=(s, master), daemon=True, name=f"term-r-{s.id}").start()
        threading.Thread(target=self._wait_popen, args=(s,), daemon=True, name=f"term-w-{s.id}").start()

    # ---- pipes (fallback, also a-Shell on iOS)
    def _start_pipes(self, s, argv, cwd, env, policy, long_running):
        kw = dict(stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT, cwd=cwd, env=env, bufsize=0)
        if IS_WIN:
            flags = sbx.CREATE_NEW_PROCESS_GROUP | sbx.CREATE_NO_WINDOW
            job = None
            try:
                job = sbx.WindowsJob(memory_mb=policy.memory_mb if policy.level != "none" else 0,
                                     ui_restrict=policy.ui_restrict)
            except Exception:
                job = None
            # documented calls only: the shell is placed in its job right after it starts (it needs far longer
            # than that to run anything), instead of starting it suspended and resuming it through ntdll
            s.proc = subprocess.Popen(argv, creationflags=flags, **kw)
            if job is not None and not job.assign_handle(s.proc._handle):
                job.close()
                job = None
            s.job = job
        else:
            limits = sbx.posix_limits(policy, cpu=not long_running) if self.app.platform != "ios" else None
            s.proc = subprocess.Popen(argv, start_new_session=self.app.platform != "ios", preexec_fn=limits,
                                      close_fds=True, **kw)
        s.pid, s.backend, s.fd = s.proc.pid, "pipes", s.proc.stdout.fileno()
        target = self._read_fd if not IS_WIN else self._read_stream
        threading.Thread(target=target, args=(s, s.fd) if not IS_WIN else (s,), daemon=True).start()
        threading.Thread(target=self._wait_popen, args=(s,), daemon=True).start()

    # ---- Windows ConPTY (pywinpty)
    def _start_conpty(self, s, argv, cwd, env, rows, cols, policy):
        from winpty import PtyProcess
        s.pty = PtyProcess.spawn(argv, cwd=cwd, env=env, dimensions=(rows, cols))
        s.pid, s.backend = s.pty.pid, "conpty"
        try:
            s.job = sbx.WindowsJob(memory_mb=policy.memory_mb if policy.level != "none" else 0,
                                   ui_restrict=policy.ui_restrict)
            s.job.assign_pid(s.pid)
        except Exception:
            s.job = None
        threading.Thread(target=self._read_conpty, args=(s,), daemon=True).start()
        threading.Thread(target=self._wait_conpty, args=(s,), daemon=True).start()

    # ---- in-process python (iOS hosts without process spawning)
    def _start_inproc(self, s, code, timeout):
        from .inproc import run_python
        s.backend, s.pid = "inproc", os.getpid()

        def work():
            s._go.wait(5)
            code_, _ = run_python(code, s.cwd, timeout, s.stop_flag, on_output=lambda t: (s.append(t), self._wake.set()))
            if s.status == "running" and code_ == 124:
                s.status, s.kill_reason = "timeout", f"timeout after {timeout}s"
            elif s.status == "running" and code_ in (130, 137):
                s.status = "killed"
            s.reader_done.set()
            self._finish(s, code_)
        threading.Thread(target=work, daemon=True).start()

    # ------------------------------------------------------------------ readers / waiters
    def _read_fd(self, s: Session, fd: int):
        s._go.wait(5)
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        while True:
            if s.closing_at and time.time() - s.closing_at > 1.0:
                break
            try:
                r, _, _ = select.select([fd], [], [], 0.2)
            except (OSError, ValueError):
                break
            if not r:
                if s.closing_at:
                    break
                continue
            try:
                data = os.read(fd, 65536)
            except OSError:
                break
            if not data:
                break
            s.append(dec.decode(data))
            self._wake.set()
        s.append(dec.decode(b"", final=True))
        s.reader_done.set()

    def _read_stream(self, s: Session):
        s._go.wait(5)
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        stream = s.proc.stdout
        while True:
            try:
                data = stream.read(65536)
            except (OSError, ValueError):
                break
            if not data:
                break
            s.append(dec.decode(data))
            self._wake.set()
        s.append(dec.decode(b"", final=True))
        s.reader_done.set()

    def _read_conpty(self, s: Session):
        s._go.wait(5)
        dec = codecs.getincrementaldecoder("utf-8")("replace")
        while True:
            try:
                data = s.pty.read(65536)
            except (EOFError, OSError):
                break
            if isinstance(data, bytes):
                data = dec.decode(data)
            s.append(data)
            self._wake.set()
        s.reader_done.set()

    def _wait_popen(self, s: Session):
        rc = s.proc.wait()
        if not s.reader_done.wait(1.5):
            s.closing_at = time.time()
            s.reader_done.wait(2.0)
        if s.backend == "pty":
            try:
                os.close(s.fd)
            except OSError:
                pass
        for stream in (s.proc.stdin, s.proc.stdout):
            try:
                stream and stream.close()
            except Exception:
                pass
        self._finish(s, rc if rc >= 0 else 128 - rc)

    def _wait_conpty(self, s: Session):
        while s.pty.isalive():
            time.sleep(0.1)
        s.reader_done.wait(2.0)
        code = s.pty.exitstatus
        try:
            s.pty.close(force=True)
        except Exception:
            pass
        self._finish(s, int(code) if code is not None else -1)

    def _finish(self, s: Session, code: int):
        if s.done.is_set():
            return
        s.exit_code = code
        if s.status in ("running", "starting"):
            s.status = "exited"
        s.ended = time.time()
        self._flush_session(s)
        s.close_log()
        if s.job is not None:
            try:
                s.job.close()          # kill-on-close: no orphans left behind
            except Exception:
                pass
        try:
            self.app.db.execute("UPDATE commands SET ended=?, exit_code=?, status=?, output_bytes=? WHERE id=?",
                                (s.ended, code, s.status, s.offset, s.command_id))
        except Exception:      # database already closed during shutdown
            pass
        self.app.audit.record("command_exit", command_id=s.command_id, session_id=s.id, task_id=s.task_id,
                              exit_code=code, status=s.status, duration=round(s.ended - s.started, 3),
                              output_chars=s.offset, kill_reason=s.kill_reason)
        self.app.events.emit("term_exit", session_id=s.id, command_id=s.command_id, exit_code=code, status=s.status,
                             duration=round(s.ended - s.started, 3), task_id=s.task_id, kill_reason=s.kill_reason)
        s.done.set()

    def _flush_session(self, s: Session):
        with s.emit_lock:
            p = s.take_pending()
            if p:
                self.app.events.emit("term_output", session_id=s.id, data=p[0], offset=p[1])

    def _flush_loop(self):
        while True:
            self._wake.wait(0.25)
            self._wake.clear()
            time.sleep(0.03)
            now = time.time()
            for s in list(self._sessions.values()):
                if s.done.is_set():
                    continue
                self._flush_session(s)
                if s.deadline and now > s.deadline and s.status == "running":
                    self._kill(s, f"timeout after {round(s.deadline - s.started)}s", status="timeout")

    # ------------------------------------------------------------------ killing
    def _kill(self, s: Session, reason: str, status: str = "killed"):
        if s.done.is_set() or s.status in ("killed", "timeout"):
            return
        s.status, s.kill_reason = status, reason
        threading.Thread(target=self._do_kill, args=(s,), daemon=True).start()

    def _do_kill(self, s: Session):
        if s.backend == "inproc":
            s.stop_flag.set()
            return
        kids = _descendants(s.pid) if s.pid else []
        if IS_WIN:
            if s.job is not None:
                try:
                    s.job.terminate(1)
                except Exception:
                    pass
            if s.backend == "conpty":
                try:
                    s.pty.terminate(force=True)
                except Exception:
                    pass
            for k in kids:
                try:
                    k.kill()
                except Exception:
                    pass
            if s.proc is not None:
                try:
                    s.proc.kill()
                except Exception:
                    pass
            return
        for sig, wait in ((signal.SIGTERM, 1.5), (signal.SIGKILL, 0)):
            try:
                os.killpg(s.pid, sig)
            except (ProcessLookupError, PermissionError, OSError):
                pass
            for k in kids:
                try:
                    k.send_signal(sig)
                except Exception:
                    pass
            deadline = time.time() + wait
            while time.time() < deadline and s.proc is not None and s.proc.poll() is None:
                time.sleep(0.05)
            if s.proc is not None and s.proc.poll() is not None and not any(_alive(k) for k in kids):
                break

    def _result(self, s: Session) -> dict:
        raw = s.tail(TAIL + 4000)
        out = clean_output(raw)[-TAIL:]
        return {"ok": s.status == "exited" and s.exit_code == 0, **s.summary(), "output": out,
                "truncated": s.offset > len(raw)}

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        app = self.app

        def run_assess(a, ctx):
            try:
                cwd = self._resolve_cwd(a.get("cwd"))
            except FileNotFoundError:
                cwd = str(app.workspace)
            return self.assess_command(a["command"], a.get("shell", "auto"), cwd)

        def run_handler(a, ctx):
            r = self.run(a["command"], a.get("shell", "auto"), a.get("cwd"), a.get("timeout"), task_id=ctx.task_id,
                         background=bool(a.get("background")), preapproved=True)
            if r.get("output") and len(r["output"]) > 8000:
                r["output"] = "...[earlier output truncated]...\n" + r["output"][-8000:]
            return r

        reg.register(Tool(
            "run_command", "Run a real command in a visible terminal (PowerShell on Windows, bash elsewhere). "
            "Output is streamed live to the user. Use background=true for dev servers/watchers.",
            {"type": "object", "properties": {
                "command": {"type": "string", "description": "exact command line"},
                "shell": {"type": "string", "enum": SHELLS, "description": "auto = PowerShell on Windows, bash elsewhere"},
                "cwd": {"type": "string", "description": "working folder (default: WONBA workspace)"},
                "timeout": {"type": "integer", "description": "seconds before the process is killed (default 900)"},
                "background": {"type": "boolean", "description": "start and return immediately"}},
             "required": ["command"]},
            run_handler, assess=run_assess, group="exec",
            summary=lambda a: f"[{a.get('shell', 'auto')}] {a['command']}" + (f"   (in {a['cwd']})" if a.get("cwd") else "")))

        def read_handler(a, ctx):
            r = self.read(a["session_id"], a.get("offset", 0))
            if r.get("ok"):
                r["data"] = clean_output(r["data"])[-8000:]
            return r
        reg.register(Tool("terminal_read", "Read output of a terminal session (e.g. a background dev server).",
                          {"type": "object", "properties": {"session_id": {"type": "string"},
                                                            "offset": {"type": "integer"}}, "required": ["session_id"]},
                          read_handler, categories=("read",), group="exec"))
        reg.register(Tool("terminal_stop", "Stop a process that WONBA started (kills its whole process tree).",
                          {"type": "object", "properties": {"session_id": {"type": "string"}}, "required": ["session_id"]},
                          lambda a, ctx: self.kill(a["session_id"], "agent"),
                          assess=lambda a, ctx: Assessment({"write"}, ["stops a process started by WONBA"]),
                          group="exec", summary=lambda a: f"stop terminal session {a['session_id']}"))
        reg.register(Tool("terminal_list", "List terminal sessions started by WONBA with status and exit codes.",
                          {"type": "object", "properties": {}},
                          lambda a, ctx: {"sessions": self.sessions()[-30:]}, categories=("read",), group="exec"))

        def code_assess(a, ctx):
            lang = a["language"]
            if lang in ("powershell", "bash"):
                return self.assess_command(a["code"], "powershell" if lang == "powershell" else "bash", str(app.workspace))
            return self.assess_command(a["code"], "python", str(app.workspace)) if lang == "python" else \
                Assessment({"execute"}, [f"runs {lang} code"]).merge(
                    Assessment({c for c in analyze_command(a["code"]).categories
                                if c in {"credential", "destructive", "network_send", "download", "publish"}}))

        def code_handler(a, ctx):
            return self.run_code(a["language"], a["code"], a.get("timeout"), ctx.task_id)

        reg.register(Tool("code_run", "Write code to a file in the isolated workspace and run it for real "
                          "(restricted sandbox: secrets removed from env, resource limits).",
                          {"type": "object", "properties": {
                              "language": {"type": "string", "enum": ["python", "node", "javascript", "powershell", "bash"]},
                              "code": {"type": "string"}, "timeout": {"type": "integer"}},
                           "required": ["language", "code"]},
                          code_handler, assess=code_assess, group="exec",
                          summary=lambda a: f"run {a['language']} code ({len(a['code'])} chars)"))

    def run_code(self, language: str, code: str, timeout=None, task_id: str = "") -> dict:
        runs = Path(self.app.workspace) / ".wonba" / "runs"
        runs.mkdir(parents=True, exist_ok=True)
        rid = uuid.uuid4().hex[:8]
        if language == "python" and self.app.platform == "ios":
            return self.run(code, "python", str(runs), timeout, task_id=task_id, preapproved=True,
                            sandbox="restricted", title="python code")
        ext = {"python": "py", "node": "js", "javascript": "js", "powershell": "ps1", "bash": "sh"}[language]
        f = runs / f"run_{rid}.{ext}"
        f.write_text(code, encoding="utf-8")
        q = lambda p: f'"{p}"'   # noqa: E731
        if language == "python":
            cmd, shell = f"{q(_python_exe())} -u {q(f)}", ("cmd" if IS_WIN else "sh")
        elif language in ("node", "javascript"):
            node = shutil.which("node")
            if not node:
                return {"ok": False, "error": "Node.js is not installed (use tool_install node)"}
            cmd, shell = f"{q(node)} {q(f)}", ("cmd" if IS_WIN else "sh")
        elif language == "powershell":
            cmd, shell = f"& {q(f)}" if IS_WIN else f". {q(f)}", "powershell"
        else:
            cmd, shell = f"bash {q(f)}", "bash"
        r = self.run(cmd, shell, str(runs), timeout, task_id=task_id, preapproved=True, sandbox="restricted",
                     title=f"{language} code")
        r["file"] = str(f)
        return r


def _alive(p) -> bool:
    try:
        return p.is_running() and p.status() != "zombie"
    except Exception:
        return False


def _set_winsize(fd, rows, cols):
    if IS_WIN:
        return
    try:
        fcntl.ioctl(fd, termios.TIOCSWINSZ, struct.pack("HHHH", int(rows), int(cols), 0, 0))
    except OSError:
        pass
