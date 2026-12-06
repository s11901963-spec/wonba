"""download_file: fetch an http(s) URL into the workspace with a size cap, resume, SHA-256 and executable flagging.

Every download is a "download" action (always a separate approval) and a network tool (disabled in offline mode).
Standard library only (urllib); progress goes to the event bus and the audit log.
"""
from __future__ import annotations

import hashlib
import json
import os
import re
import time
import urllib.error
import urllib.request
from pathlib import Path
from urllib.parse import unquote, urlparse

from ..agent.tools import Tool
from ..core.risk import Assessment, assess_path

DEFAULT_MAX_MB = 500
EXEC_EXT = {".exe", ".msi", ".bat", ".cmd", ".ps1", ".vbs", ".vbe", ".js", ".jse", ".wsf", ".scr", ".com", ".dll", ".lnk",
            ".jar", ".sh", ".bash", ".run", ".appimage", ".app", ".dmg", ".pkg", ".deb", ".rpm", ".apk",
            ".py", ".pl", ".rb", ".hta", ".reg", ".cpl", ".msix", ".appx"}
EXEC_TYPES = ("application/x-msdownload", "application/x-msdos-program", "application/x-dosexec", "application/x-sh",
              "application/x-executable", "application/x-elf", "application/vnd.microsoft.portable-executable",
              "application/x-msi", "application/java-archive", "application/x-bat", "application/x-powershell",
              "application/x-apple-diskimage", "application/vnd.android.package-archive", "application/x-mach-binary")
MAGIC = ((b"MZ", "Windows PE executable"), (b"\x7fELF", "ELF executable"), (b"#!", "script with a shebang line"),
         (b"\xcf\xfa\xed\xfe", "Mach-O executable"), (b"\xca\xfe\xba\xbe", "Mach-O/Java class"))


class DownloadError(Exception):
    pass


class _Redirects(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        if urlparse(newurl).scheme not in ("http", "https"):
            raise DownloadError(f"redirect to a non-http(s) URL refused: {newurl[:100]}")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _is_loopback(host: str) -> bool:
    return host in ("localhost", "127.0.0.1", "::1") or host.startswith("127.")


class Downloader:
    def __init__(self, app):
        self.app = app

    # ------------------------------------------------------------------ helpers
    def max_bytes(self) -> int:
        mb = self.app.settings.get("downloads.max_mb", DEFAULT_MAX_MB)
        try:
            return int(float(mb) * 2**20)
        except (TypeError, ValueError):
            return DEFAULT_MAX_MB * 2**20

    def resolve(self, path: str) -> Path:
        p = Path(os.path.expandvars(os.path.expanduser(str(path or "."))))
        if not p.is_absolute():
            p = Path(self.app.workspace) / p
        return Path(os.path.abspath(p))

    @staticmethod
    def check_url(url: str) -> str:
        u = urlparse(str(url or ""))
        if u.scheme not in ("http", "https") or not u.hostname:
            raise DownloadError("only http:// and https:// URLs are allowed")
        if u.username or u.password:
            raise DownloadError("URLs with embedded credentials are refused")
        return u.hostname.lower()

    def assess(self, a: dict, ctx=None) -> Assessment:
        r = Assessment().add("download", f"download {a.get('url')}")
        r.add("network", "")
        try:
            r.add("network", f"host {self.check_url(a.get('url'))}")
        except DownloadError as e:
            r.add("network", str(e))
        if a.get("dest"):
            r.merge(assess_path(str(self.resolve(a["dest"])), "write", str(self.app.workspace), str(self.app.data_dir),
                                str(self.app.workspace)))
        return r

    @staticmethod
    def _filename(url: str, headers) -> str:
        cd = headers.get("Content-Disposition") or ""
        m = re.search(r"filename\*=(?:UTF-8'')?([^;]+)", cd, re.I) or re.search(r'filename="?([^";]+)"?', cd, re.I)
        name = unquote(m.group(1).strip().strip('"')) if m else unquote(os.path.basename(urlparse(url).path))
        name = re.sub(r'[\\/:*?"<>|\x00-\x1f]', "_", os.path.basename(name)).strip(" .")
        return name or "download.bin"

    @staticmethod
    def classify(path: Path, content_type: str, head: bytes) -> tuple[bool, str]:
        ext = path.suffix.lower()
        if ext in EXEC_EXT:
            return True, f"executable/script extension {ext}"
        ct = (content_type or "").split(";")[0].strip().lower()
        if ct in EXEC_TYPES:
            return True, f"executable content-type {ct}"
        for sig, why in MAGIC:
            if head.startswith(sig):
                return True, f"file content looks like a {why}"
        return False, ""

    def _opener(self, host: str):
        handlers = [_Redirects()]
        if _is_loopback(host):                                   # never send loopback traffic through an HTTP proxy
            handlers.append(urllib.request.ProxyHandler({}))
        return urllib.request.build_opener(*handlers)

    def _emit(self, name, **kw):
        self.app.events.emit(name, **kw)

    # ------------------------------------------------------------------ download
    def download(self, url: str, dest: str | None = None, expected_sha256: str | None = None, resume: bool = True,
                 overwrite: bool = False, timeout: float = 30.0, task_id: str = "") -> dict:
        host = self.check_url(url)
        if self.app.offline:
            return {"ok": False, "error": "offline mode: downloads are disabled"}
        cap = self.max_bytes()
        want = (expected_sha256 or "").strip().lower() or None
        if want and not re.fullmatch(r"[0-9a-f]{64}", want):
            return {"ok": False, "error": "expected_sha256 must be 64 hex characters"}
        target = self.resolve(dest) if dest else self.resolve(".")
        is_dir = target.is_dir() or (dest or "").endswith(("/", "\\")) or not dest
        t0 = time.time()
        opener = self._opener(host)
        part_for_dir = None

        def open_req(offset: int, etag: str | None):
            hdr = {"User-Agent": "WONBA-downloader/1.0", "Accept-Encoding": "identity"}
            if offset > 0:
                hdr["Range"] = f"bytes={offset}-"
                if etag:
                    hdr["If-Range"] = etag
            return opener.open(urllib.request.Request(url, headers=hdr), timeout=timeout)

        # When dest is a directory the file name comes from the response, so the partial file is keyed by URL.
        if is_dir:
            part_for_dir = target / (".wonba-" + hashlib.sha1(url.encode()).hexdigest()[:16] + ".part")
        part = part_for_dir if is_dir else target.with_name(target.name + ".part")
        meta_path = part.with_name(part.name + ".json")
        offset, etag = 0, None
        if resume and part.is_file():
            offset = part.stat().st_size
            try:
                etag = json.loads(meta_path.read_text()).get("etag")
            except Exception:
                etag = None
        else:
            part.unlink(missing_ok=True)
        try:
            part.parent.mkdir(parents=True, exist_ok=True)
        except OSError as e:
            return {"ok": False, "error": f"cannot create folder: {e}"}
        self.app.audit.record("download_start", url=url, dest=str(target), resume_offset=offset, cap_bytes=cap, task_id=task_id)
        self._emit("download_started", url=url, dest=str(target), resume_offset=offset)

        try:
            try:
                resp = open_req(offset, etag)
            except urllib.error.HTTPError as e:
                if e.code == 416 and offset:                       # asked beyond the end: partial may already be complete
                    total_hdr = e.headers.get("Content-Range", "")
                    m = re.search(r"/(\d+)$", total_hdr)
                    if m and int(m.group(1)) == offset:
                        return self._finish(part, meta_path, target, is_dir, url, e.headers, offset, offset, 0, want, cap,
                                            overwrite, t0, resumed=True, filename=None)
                    part.unlink(missing_ok=True)
                    offset = 0
                    resp = open_req(0, None)
                else:
                    return {"ok": False, "error": f"HTTP {e.code} {e.reason}", "status": e.code, "url": url}
            status = resp.status
            headers = resp.headers
            clen = headers.get("Content-Length")
            clen = int(clen) if clen and clen.isdigit() else None
            if status == 206:
                m = re.match(r"bytes (\d+)-(\d+)/(\d+|\*)", headers.get("Content-Range", ""))
                if not m or int(m.group(1)) != offset:
                    resp.close()
                    return {"ok": False, "error": "server sent a Range response that does not match the partial file"}
                total = int(m.group(3)) if m.group(3).isdigit() else (offset + clen if clen is not None else None)
                resumed = True
            else:                                                  # 200: server ignored Range (or file changed) -> restart
                if offset:
                    part.unlink(missing_ok=True)
                    offset = 0
                total = clen
                resumed = False
            if total is not None and total > cap:
                resp.close()
                part.unlink(missing_ok=True)
                meta_path.unlink(missing_ok=True)
                return {"ok": False, "error": f"size cap exceeded: the server announces {total} bytes, the limit is {cap} "
                        f"bytes (setting downloads.max_mb)", "content_length": total, "cap_bytes": cap, "url": url}
            if clen is not None and total is not None and offset + clen != total and status == 206:
                total = offset + clen
            meta_path.write_text(json.dumps({"etag": headers.get("ETag") or headers.get("Last-Modified"), "url": url,
                                             "total": total}), encoding="utf-8")
            got, last = 0, 0.0
            sha = hashlib.sha256()
            if offset:
                with part.open("rb") as fh:                         # hash the part we already have
                    for chunk in iter(lambda: fh.read(1 << 20), b""):
                        sha.update(chunk)
            head = b""
            with part.open("ab" if offset else "wb") as fh:
                while True:
                    self.app.stop.check()
                    chunk = resp.read(64 * 1024)
                    if not chunk:
                        break
                    if offset + got + len(chunk) > cap:
                        fh.close()
                        resp.close()
                        part.unlink(missing_ok=True)
                        meta_path.unlink(missing_ok=True)
                        return {"ok": False, "error": f"size cap exceeded while streaming (> {cap} bytes, setting "
                                f"downloads.max_mb); partial file removed", "cap_bytes": cap, "received": offset + got,
                                "url": url}
                    fh.write(chunk)
                    sha.update(chunk)
                    if len(head) < 8:
                        head += chunk[:8]
                    got += len(chunk)
                    now = time.time()
                    if now - last >= 0.4:
                        last = now
                        self._emit("download_progress", url=url, dest=str(target), received=offset + got, total=total,
                                   percent=round(100 * (offset + got) / total, 1) if total else None)
            resp.close()
            if total is not None and offset + got != total:
                return {"ok": False, "error": f"connection closed early at {offset + got}/{total} bytes; the partial file "
                        f"was kept, call download_file again to resume", "received": offset + got, "total": total,
                        "partial": str(part), "resumable": True, "url": url}
            return self._finish(part, meta_path, target, is_dir, url, headers, offset, offset + got, got, want, cap,
                                overwrite, t0, resumed=resumed, sha=sha.hexdigest(), filename=self._filename(url, headers))
        except DownloadError as e:
            return {"ok": False, "error": str(e), "url": url}
        except urllib.error.URLError as e:
            return {"ok": False, "error": f"network error: {e.reason}", "url": url, "partial": str(part) if part.exists() else None}
        except (TimeoutError, ConnectionError, OSError) as e:
            if getattr(e, "errno", None) in (28,):                 # ENOSPC
                return {"ok": False, "error": f"disk full: {e}"}
            return {"ok": False, "error": f"download interrupted: {type(e).__name__}: {e}; the partial file was kept for resume",
                    "partial": str(part) if part.exists() else None, "resumable": True, "url": url}
        except http_incomplete() as e:
            return {"ok": False, "error": f"connection closed early: {e}; the partial file was kept for resume",
                    "partial": str(part) if part.exists() else None, "resumable": True, "url": url}

    def _finish(self, part, meta_path, target, is_dir, url, headers, offset, size, got, want, cap, overwrite, t0, resumed,
                sha=None, filename=None) -> dict:
        if sha is None:
            h = hashlib.sha256()
            with part.open("rb") as fh:
                for chunk in iter(lambda: fh.read(1 << 20), b""):
                    h.update(chunk)
            sha = h.hexdigest()
        final = target / (filename or self._filename(url, headers)) if is_dir else target
        if final.exists() and not overwrite:
            return {"ok": False, "error": f"destination exists: {final} (pass overwrite=true)", "partial": str(part),
                    "sha256": sha, "size": size}
        with part.open("rb") as fh:
            head = fh.read(8)
        if want and sha != want:
            part.unlink(missing_ok=True)
            meta_path.unlink(missing_ok=True)
            self.app.audit.record("download_failed", url=url, reason="sha256 mismatch", sha256=sha, expected=want)
            return {"ok": False, "error": "sha256 mismatch: the downloaded file was deleted", "sha256": sha,
                    "expected_sha256": want, "verified": False, "size": size, "url": url}
        os.replace(part, final)
        meta_path.unlink(missing_ok=True)
        ctype = headers.get("Content-Type", "")
        is_exec, why = self.classify(final, ctype, head)
        res = {"ok": True, "path": str(final), "size": final.stat().st_size, "sha256": sha, "verified": bool(want) and sha == want,
               "content_type": ctype, "url": url, "resumed": resumed, "resumed_from": offset if resumed else 0,
               "bytes_transferred": got, "duration": round(time.time() - t0, 2), "status": 206 if resumed else 200,
               "executable": is_exec, "cap_bytes": cap}
        if is_exec:
            res["executable_reason"] = why
            res["warning"] = "this file is executable/script content: it was NOT run; running it needs its own approval"
        self.app.audit.record("download_done", url=url, path=str(final), size=res["size"], sha256=sha,
                              executable=is_exec, resumed=resumed)
        self._emit("download_finished", url=url, path=str(final), size=res["size"], sha256=sha, executable=is_exec)
        return res

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        S = {"type": "string"}
        reg.register(Tool(
            "download_file",
            "Download an http(s) URL into the workspace (size cap, resume, SHA-256, executables flagged and never run).",
            {"type": "object", "properties": {"url": S, "dest": S, "expected_sha256": S, "resume": {"type": "boolean"},
                                              "overwrite": {"type": "boolean"}}, "required": ["url"]},
            lambda a, c: self.download(a["url"], a.get("dest"), a.get("expected_sha256"), a.get("resume", True),
                                       a.get("overwrite", False), task_id=c.task_id),
            assess=self.assess, group="system", network=True, platforms=("windows", "linux", "macos", "ios"),
            summary=lambda a: f"download {a.get('url')} -> {a.get('dest') or 'workspace'}"))


def http_incomplete():
    import http.client
    return http.client.IncompleteRead
