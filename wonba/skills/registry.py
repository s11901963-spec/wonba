"""Registry of remotely installed skills (SQLite via wonba/core/db.py) with version history for rollback.

skill_registry: one row per installed remote skill (the active version).
skill_history:  one row per version ever installed; superseded versions keep their folder so rollback works.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import time
from pathlib import Path

SCHEMA = """
CREATE TABLE IF NOT EXISTS skill_registry(name TEXT PRIMARY KEY, source TEXT, repo TEXT, path TEXT, url TEXT, ref TEXT,
    commit_sha TEXT, version TEXT, sha256 TEXT, license TEXT, risk TEXT, files INTEGER, enabled INTEGER DEFAULT 1,
    pinned INTEGER DEFAULT 0, installed_at REAL, updated_at REAL);
CREATE TABLE IF NOT EXISTS skill_history(id INTEGER PRIMARY KEY AUTOINCREMENT, name TEXT, source TEXT, repo TEXT, path TEXT,
    ref TEXT, commit_sha TEXT, version TEXT, sha256 TEXT, license TEXT, risk TEXT, files INTEGER, folder TEXT,
    active INTEGER DEFAULT 0, installed_at REAL, replaced_at REAL);
"""
COLS = ("name", "source", "repo", "path", "url", "ref", "commit_sha", "version", "sha256", "license", "risk", "files")


def manifest_sha256(files: dict) -> str:
    h = hashlib.sha256()
    for rel in sorted(files):
        h.update(rel.encode("utf-8") + b"\0" + hashlib.sha256(files[rel]).digest())
    return h.hexdigest()


class SkillRegistry:
    def __init__(self, app):
        self.app, self.db = app, app.db
        with self.db.lock:
            self.db.conn.executescript(SCHEMA)
        self.versions_dir = Path(app.data_dir) / "skills_versions"

    # ---- rows
    def get(self, name: str) -> dict | None:
        return self.db.one("SELECT * FROM skill_registry WHERE name=?", (name,))

    def list(self) -> list[dict]:
        rows = self.db.query("SELECT * FROM skill_registry ORDER BY name")
        for r in rows:
            r["enabled"], r["pinned"] = bool(r["enabled"]), bool(r["pinned"])
            r["versions"] = self.history(r["name"])
        return rows

    def history(self, name: str) -> list[dict]:
        rows = self.db.query("SELECT id,commit_sha,version,sha256,risk,files,active,installed_at,replaced_at,folder "
                             "FROM skill_history WHERE name=? ORDER BY id DESC", (name,))
        for r in rows:
            r["active"] = bool(r["active"])
            r["kept"] = bool(r["active"]) or Path(r["folder"] or "/nonexistent").is_dir()
        return rows

    def record_install(self, rec: dict, folder: Path) -> None:
        now = time.time()
        old = self.get(rec["name"])
        vals = [rec.get(c, "") for c in COLS]
        if old:
            self.db.execute("UPDATE skill_registry SET " + ",".join(f"{c}=?" for c in COLS[1:]) + ",updated_at=? WHERE name=?",
                            vals[1:] + [now, rec["name"]])
            self.db.execute("UPDATE skill_history SET active=0, replaced_at=? WHERE name=? AND active=1", (now, rec["name"]))
        else:
            self.db.execute("INSERT INTO skill_registry(" + ",".join(COLS) + ",enabled,pinned,installed_at,updated_at) "
                            "VALUES(" + ",".join("?" * len(COLS)) + ",1,0,?,?)", vals + [now, now])
        self.db.execute("INSERT INTO skill_history(name,source,repo,path,ref,commit_sha,version,sha256,license,risk,files,folder,"
                        "active,installed_at) VALUES(?,?,?,?,?,?,?,?,?,?,?,?,1,?)",
                        (rec["name"], rec.get("source", ""), rec.get("repo", ""), rec.get("path", ""), rec.get("ref", ""),
                         rec.get("commit_sha", ""), rec.get("version", ""), rec.get("sha256", ""), rec.get("license", ""),
                         rec.get("risk", ""), rec.get("files", 0), str(folder), now))

    def set_enabled(self, name: str, flag: bool):
        self.db.execute("UPDATE skill_registry SET enabled=?, updated_at=? WHERE name=?", (int(bool(flag)), time.time(), name))

    def set_pinned(self, name: str, flag: bool) -> dict:
        if not self.get(name):
            return {"ok": False, "error": f"'{name}' is not a registry-managed skill"}
        self.db.execute("UPDATE skill_registry SET pinned=? WHERE name=?", (int(bool(flag)), name))
        return {"ok": True, "name": name, "pinned": bool(flag)}

    def delete(self, name: str) -> dict | None:
        row = self.get(name)
        self.db.execute("DELETE FROM skill_registry WHERE name=?", (name,))
        return row

    def restore_row(self, row: dict):
        cols = list(row)
        self.db.execute("INSERT OR REPLACE INTO skill_registry(" + ",".join(cols) + ") VALUES(" + ",".join("?" * len(cols)) + ")",
                        [row[c] for c in cols])

    # ---- version folders
    def archive_active(self, name: str, active_dir: Path) -> Path:
        """Move the active folder into the versions area (kept for rollback) and point its history row at it."""
        row = self.db.one("SELECT id, commit_sha FROM skill_history WHERE name=? AND active=1 ORDER BY id DESC", (name,))
        dst = self.versions_dir / name / f"{int(time.time() * 1000)}-{((row or {}).get('commit_sha') or 'local')[:10]}"
        dst.parent.mkdir(parents=True, exist_ok=True)
        shutil.move(str(active_dir), str(dst))
        if row:
            self.db.execute("UPDATE skill_history SET folder=?, active=0, replaced_at=? WHERE id=?", (str(dst), time.time(), row["id"]))
        return dst

    def activate(self, hid: int, folder: str):
        """Make a kept history version the active one (rollback)."""
        h = self.db.one("SELECT * FROM skill_history WHERE id=?", (hid,))
        self.db.execute("UPDATE skill_history SET active=1, folder=?, replaced_at=NULL WHERE id=?", (folder, hid))
        self.db.execute("UPDATE skill_registry SET commit_sha=?, version=?, sha256=?, license=?, risk=?, files=?, updated_at=? WHERE name=?",
                        (h["commit_sha"], h["version"], h["sha256"], h["license"], h["risk"], h["files"], time.time(), h["name"]))

    def prune(self, name: str, keep: int = 5):
        rows = [r for r in self.history(name) if not r["active"]]
        for r in rows[keep:]:
            shutil.rmtree(r["folder"] or "", ignore_errors=True)
            self.db.execute("DELETE FROM skill_history WHERE id=?", (r["id"],))

    def dump(self) -> str:
        return json.dumps(self.list(), default=str, ensure_ascii=False)
