"""Smoke test for a packaged WONBA: start it headless on a free port, wait for its UI to answer, stop it.

    python packaging/smoke.py <path to WONBA or WONBA.exe or the AppImage>
Exit code 0 only when the UI really answered.
"""
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.request


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> int:
    for stream in (sys.stdout, sys.stderr):        # the app's log has Arabic; a Windows console may be cp1252
        stream.reconfigure(encoding="utf-8", errors="replace")
    exe = sys.argv[1]
    port = free_port()
    home = tempfile.mkdtemp(prefix="wonba-smoke-")
    env = dict(os.environ, WONBA_HOME=os.path.join(home, "data"), WONBA_WORKSPACE=os.path.join(home, "ws"),
               APPIMAGE_EXTRACT_AND_RUN="1", PYTHONIOENCODING="utf-8")
    log = open(os.path.join(home, "log.txt"), "w+", encoding="utf-8", errors="replace")
    proc = subprocess.Popen([exe, "--allow-admin", "serve", "--no-browser", "--port", str(port)], env=env, stdout=log, stderr=subprocess.STDOUT)
    url, ok, last = f"http://127.0.0.1:{port}/", False, ""
    deadline = time.time() + 120
    while time.time() < deadline and proc.poll() is None:
        try:
            with urllib.request.urlopen(url, timeout=3) as r:
                body = r.read(4096).decode("utf-8", "replace")
                ok = r.status == 200 and "<html" in body.lower()
                if ok:
                    break
        except Exception as e:  # noqa: BLE001 - still starting
            last = repr(e)
        time.sleep(1)
    proc.terminate()
    try:
        proc.wait(timeout=20)
    except subprocess.TimeoutExpired:
        proc.kill()
    log.seek(0)
    out = log.read()[-3000:]
    print(f"smoke {'OK' if ok else 'FAILED'}: {url} ({last})")
    print(out)
    return 0 if ok else 1


if __name__ == "__main__":
    sys.exit(main())
