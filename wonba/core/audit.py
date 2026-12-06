"""Append-only, hash-chained audit log (tamper-evident JSONL)."""
from __future__ import annotations

import hashlib
import json
import os
import threading
import time
from pathlib import Path

from .redact import redact_obj

GENESIS = "0" * 64


def _canon(obj) -> str:
    return json.dumps(obj, sort_keys=True, ensure_ascii=False, separators=(",", ":"), default=str)


class AuditLog:
    def __init__(self, path: Path, session: str = ""):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.session = session or hashlib.sha1(str(time.time()).encode()).hexdigest()[:12]
        self._lock = threading.Lock()
        self._seq, self._last = 0, GENESIS
        if self.path.exists():
            last_line = None
            with open(self.path, "rb") as f:
                for line in f:
                    if line.strip():
                        last_line = line
            if last_line:
                try:
                    rec = json.loads(last_line)
                    self._seq, self._last = int(rec["seq"]), rec["hash"]
                except Exception:
                    pass

    def record(self, type_: str, **fields) -> dict:
        with self._lock:
            rec = {"seq": self._seq + 1, "ts": time.strftime("%Y-%m-%dT%H:%M:%S%z"),
                   "session": self.session, "type": type_, **redact_obj(fields), "prev": self._last}
            rec["hash"] = hashlib.sha256(_canon(rec).encode("utf-8")).hexdigest()
            with open(self.path, "a", encoding="utf-8") as f:
                f.write(_canon(rec) + "\n")
                f.flush()
                os.fsync(f.fileno())
            self._seq, self._last = rec["seq"], rec["hash"]
            return rec

    def verify(self) -> dict:
        prev, count = GENESIS, 0
        if not self.path.exists():
            return {"ok": True, "count": 0}
        with open(self.path, encoding="utf-8") as f:
            for n, line in enumerate(f, 1):
                if not line.strip():
                    continue
                try:
                    rec = json.loads(line)
                except Exception:
                    return {"ok": False, "count": count, "error": f"line {n}: invalid JSON"}
                h = rec.pop("hash", None)
                if rec.get("prev") != prev:
                    return {"ok": False, "count": count, "error": f"line {n}: chain broken (prev mismatch)"}
                if hashlib.sha256(_canon(rec).encode("utf-8")).hexdigest() != h:
                    return {"ok": False, "count": count, "error": f"line {n}: record modified (hash mismatch)"}
                prev, count = h, count + 1
        return {"ok": True, "count": count, "last_hash": prev}

    def tail(self, n: int = 100, type_: str | None = None) -> list:
        if not self.path.exists():
            return []
        out = []
        with open(self.path, encoding="utf-8") as f:
            for line in f:
                if line.strip():
                    rec = json.loads(line)
                    if type_ is None or rec.get("type") == type_:
                        out.append(rec)
                        if len(out) > n * 4:
                            out = out[-n:]
        return out[-n:]
