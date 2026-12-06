"""Undo journal: every reversible change records how to reverse it. Conflicts are detected, never clobbered."""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import time
import uuid
from pathlib import Path


def file_hash(path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


class UndoJournal:
    def __init__(self, db, root: Path, audit=None, events=None):
        self.db, self.root, self.audit, self.events = db, Path(root), audit, events
        self.backups = self.root / "backups"
        self.trash = self.root / "trash"
        self.backups.mkdir(parents=True, exist_ok=True)
        self.trash.mkdir(parents=True, exist_ok=True)
        self._handlers = {}

    def register(self, kind: str, fn):
        """fn(data: dict, force: bool) -> str message; raise on failure."""
        self._handlers[kind] = fn

    def record(self, kind: str, description: str, data: dict, task_id: str = "") -> str:
        uid = uuid.uuid4().hex[:12]
        self.db.execute("INSERT INTO undo(id,ts,task_id,kind,description,data) VALUES(?,?,?,?,?,?)",
                        (uid, time.time(), task_id, kind, description, json.dumps(data, ensure_ascii=False)))
        if self.events:
            self.events.emit("undo_recorded", id=uid, kind=kind, description=description)
        return uid

    # ---- helpers used by the filesystem controller
    def before_write(self, path: str) -> dict:
        p = Path(path)
        if p.is_file():
            bid = uuid.uuid4().hex[:12]
            dst = self.backups / bid
            dst.mkdir()
            shutil.copy2(p, dst / p.name)
            return {"existed": True, "backup": str(dst / p.name)}
        return {"existed": False}

    def after_write(self, path: str, pre: dict, task_id: str = "") -> str:
        data = {"path": str(path), **pre, "new_hash": file_hash(path)}
        verb = "modified" if pre.get("existed") else "created"
        return self.record("file_write", f"{verb} {path}", data, task_id)

    def quarantine(self, path: str, task_id: str = "") -> str:
        p = Path(path)
        qdir = self.trash / uuid.uuid4().hex[:12]
        qdir.mkdir()
        dst = qdir / p.name
        shutil.move(str(p), str(dst))
        return self.record("file_delete", f"deleted (quarantined) {path}", {"path": str(p), "quarantine": str(dst)}, task_id)

    # ---- listing / applying
    def list(self, limit: int = 50, status: str | None = "available") -> list:
        sql = "SELECT * FROM undo" + (" WHERE status=?" if status else "") + " ORDER BY ts DESC LIMIT ?"
        rows = self.db.query(sql, ((status, limit) if status else (limit,)))
        for r in rows:
            r["data"] = json.loads(r["data"] or "{}")
        return rows

    def undo(self, uid: str, force: bool = False) -> dict:
        row = self.db.one("SELECT * FROM undo WHERE id=?", (uid,))
        if not row:
            return {"ok": False, "error": "unknown undo id"}
        if row["status"] != "available":
            return {"ok": False, "error": f"already {row['status']}"}
        data = json.loads(row["data"] or "{}")
        try:
            msg = self._apply(row["kind"], data, force)
            status, ok = "undone", True
        except Exception as e:  # noqa: BLE001
            msg, status, ok = str(e), "available", False
        self.db.execute("UPDATE undo SET status=?, result=? WHERE id=?", (status, msg, uid))
        if self.audit:
            self.audit.record("undo", undo_id=uid, kind=row["kind"], ok=ok, message=msg)
        if self.events:
            self.events.emit("undo_applied", id=uid, ok=ok, message=msg)
        return {"ok": ok, "message": msg}

    def undo_last(self, n: int = 1, task_id: str | None = None) -> list:
        rows = [r for r in self.list(200) if task_id is None or r["task_id"] == task_id][:n]
        return [{"id": r["id"], **self.undo(r["id"])} for r in rows]

    def _apply(self, kind: str, d: dict, force: bool) -> str:
        if kind == "file_write":
            p = Path(d["path"])
            if p.exists() and not force and file_hash(p) != d["new_hash"]:
                raise RuntimeError(f"{p} changed after WONBA wrote it; use force to overwrite")
            if d.get("existed"):
                shutil.copy2(d["backup"], p)
                return f"restored previous version of {p}"
            if p.exists():
                q = self.trash / uuid.uuid4().hex[:12]
                q.mkdir()
                shutil.move(str(p), str(q / p.name))
            return f"removed created file {p} (kept a copy in WONBA trash)"
        if kind == "file_delete":
            p = Path(d["path"])
            if p.exists() and not force:
                raise RuntimeError(f"{p} exists again; refusing to overwrite")
            p.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(d["quarantine"], str(p))
            return f"restored {p}"
        if kind == "file_move":
            src, dst = Path(d["src"]), Path(d["dst"])
            if src.exists() and not force:
                raise RuntimeError(f"{src} exists; refusing to overwrite")
            shutil.move(str(dst), str(src))
            return f"moved {dst} back to {src}"
        if kind == "dir_create":
            p = Path(d["path"])
            if p.exists():
                if any(p.iterdir()) and not force:
                    raise RuntimeError(f"{p} is not empty")
                shutil.rmtree(p) if force else os.rmdir(p)
            return f"removed folder {p}"
        if kind in self._handlers:
            return self._handlers[kind](d, force)
        raise RuntimeError(f"no undo handler for '{kind}'")
