"""Filesystem controller: every change is risk-checked, journaled for undo and announced as a real event."""
from __future__ import annotations

import fnmatch
import hashlib
import os
import re
import shutil
import time
import uuid
from pathlib import Path

from ..agent.tools import Tool
from ..core.risk import Assessment, assess_path

HARD_BLOCK = {"credential", "wonba_state"}
TEXT_ENCODINGS = ("utf-8", "utf-8-sig", "utf-16", "cp1256", "latin-1")
SKIP_DIRS = {".git", "node_modules", "__pycache__", ".venv", "venv", ".mypy_cache", ".pytest_cache", "dist", "build"}


class FileError(Exception):
    pass


def parse_search_replace(text: str) -> list[dict]:
    """Parse aider-style blocks:  <<<<<<< SEARCH\n...\n=======\n...\n>>>>>>> REPLACE"""
    rx = re.compile(r"<{5,9} SEARCH\r?\n(.*?)\r?\n?={5,9}\r?\n(.*?)\r?\n?>{5,9} REPLACE", re.S)
    return [{"search": m.group(1), "replace": m.group(2)} for m in rx.finditer(text)]


class FileController:
    def __init__(self, app):
        self.app = app
        app.undo.register("copy_tree", self._undo_copy_tree)

    # ------------------------------------------------------------------ helpers
    def resolve(self, path: str) -> Path:
        p = Path(os.path.expandvars(os.path.expanduser(str(path or "."))))
        if not p.is_absolute():
            p = Path(self.app.workspace) / p
        return Path(os.path.abspath(p))

    def assess(self, path: str, op: str) -> Assessment:
        return assess_path(str(self.resolve(path)), op, str(self.app.workspace), str(self.app.data_dir),
                           str(self.app.workspace))

    def _check(self, path: str, op: str) -> Path:
        a = self.assess(path, op)
        bad = a.categories & HARD_BLOCK
        if bad:
            raise PermissionError(f"blocked ({', '.join(sorted(bad))}): {'; '.join(a.reasons)}")
        return self.resolve(path)

    def _event(self, path, action, task_id="", **kw):
        self.app.events.emit("file_changed", path=str(path), action=action, task_id=task_id, **kw)

    @staticmethod
    def _decode(raw: bytes) -> tuple[str, str]:
        for enc in TEXT_ENCODINGS:
            try:
                return raw.decode(enc), enc
            except UnicodeDecodeError:
                continue
        return raw.decode("utf-8", "replace"), "utf-8?"

    # ------------------------------------------------------------------ read side
    def list_dir(self, path=".", pattern="*", recursive=False, max_items=500) -> dict:
        root = self._check(path, "read")
        if not root.is_dir():
            raise FileError(f"not a directory: {root}")
        items, truncated = [], False
        walker = root.rglob(pattern) if recursive else root.glob(pattern)
        for p in walker:
            if recursive and any(part in SKIP_DIRS for part in p.relative_to(root).parts[:-1]):
                continue
            if len(items) >= max_items:
                truncated = True
                break
            try:
                st = p.stat()
                items.append({"name": p.name, "path": str(p), "type": "dir" if p.is_dir() else "file",
                              "size": st.st_size if p.is_file() else None, "mtime": round(st.st_mtime)})
            except OSError:
                continue
        items.sort(key=lambda i: (i["type"] != "dir", i["name"].lower()))
        return {"path": str(root), "items": items, "count": len(items), "truncated": truncated}

    def read_text(self, path, max_bytes=200_000, offset=0) -> dict:
        p = self._check(path, "read")
        if not p.is_file():
            raise FileError(f"not a file: {p}")
        size = p.stat().st_size
        with open(p, "rb") as f:
            f.seek(max(0, int(offset)))
            raw = f.read(int(max_bytes))
        if b"\x00" in raw[:8000] and not raw.startswith((b"\xff\xfe", b"\xfe\xff")):
            return {"path": str(p), "binary": True, "size": size, "preview_hex": raw[:64].hex()}
        text, enc = self._decode(raw)
        return {"path": str(p), "content": text, "size": size, "encoding": enc,
                "truncated": offset + len(raw) < size, "next_offset": offset + len(raw)}

    def info(self, path) -> dict:
        p = self._check(path, "read")
        if not p.exists():
            return {"path": str(p), "exists": False}
        st = p.stat()
        out = {"path": str(p), "exists": True, "type": "dir" if p.is_dir() else "file", "size": st.st_size,
               "mtime": round(st.st_mtime), "in_workspace": str(p).startswith(str(self.app.workspace))}
        if p.is_file() and st.st_size <= 200 * 1024 * 1024:
            h = hashlib.sha256()
            with open(p, "rb") as f:
                for chunk in iter(lambda: f.read(1 << 20), b""):
                    h.update(chunk)
            out["sha256"] = h.hexdigest()
        return out

    def search(self, root=".", pattern="*", content=None, max_results=100, max_file_mb=5, regex=False) -> dict:
        base = self._check(root, "read")
        rx = re.compile(content if regex else re.escape(content), re.I) if content else None
        results, scanned = [], 0
        for dirpath, dirnames, filenames in os.walk(base):
            dirnames[:] = [d for d in dirnames if d not in SKIP_DIRS]
            for fn in filenames:
                if not fnmatch.fnmatch(fn.lower(), pattern.lower()):
                    continue
                fp = Path(dirpath) / fn
                if self.assess(str(fp), "read").categories & HARD_BLOCK:
                    continue
                if rx is None:
                    results.append({"path": str(fp)})
                else:
                    scanned += 1
                    try:
                        if fp.stat().st_size > max_file_mb * 1024 * 1024:
                            continue
                        text, _ = self._decode(fp.read_bytes())
                    except OSError:
                        continue
                    for n, line in enumerate(text.splitlines(), 1):
                        if rx.search(line):
                            results.append({"path": str(fp), "line": n, "text": line.strip()[:300]})
                            if len(results) >= max_results:
                                break
                if len(results) >= max_results:
                    return {"results": results, "truncated": True, "scanned": scanned}
        return {"results": results, "truncated": False, "scanned": scanned}

    # ------------------------------------------------------------------ write side (journaled)
    def _ensure_parent(self, p: Path, task_id: str):
        missing = []
        cur = p.parent
        while not cur.exists():
            missing.append(cur)
            cur = cur.parent
        if missing:
            p.parent.mkdir(parents=True, exist_ok=True)
            top = missing[-1]
            self.app.undo.record("dir_create", f"created folder {top}", {"path": str(top)}, task_id)

    def write_text(self, path, content: str, mode="overwrite", task_id="", encoding="utf-8") -> dict:
        p = self._check(path, "write")
        if p.is_dir():
            raise FileError(f"is a directory: {p}")
        if mode == "create" and p.exists():
            raise FileError(f"already exists: {p}")
        self._ensure_parent(p, task_id)
        pre = self.app.undo.before_write(str(p))
        if mode == "append" and p.exists():
            with open(p, "a", encoding=encoding, newline="") as f:
                f.write(content)
        else:
            tmp = p.with_name(f".{p.name}.{uuid.uuid4().hex[:6]}.tmp")
            with open(tmp, "w", encoding=encoding, newline="") as f:
                f.write(content)
            os.replace(tmp, p)
        uid = self.app.undo.after_write(str(p), pre, task_id)
        action = "modified" if pre.get("existed") else "created"
        self._event(p, action, task_id, size=p.stat().st_size, preview=content[:400], undo_id=uid)
        return {"path": str(p), "action": action, "bytes": p.stat().st_size, "undo_id": uid}

    def edit(self, path, edits=None, blocks: str | None = None, task_id="") -> dict:
        p = self._check(path, "write")
        if not p.is_file():
            raise FileError(f"not a file: {p}")
        edits = list(edits or []) + (parse_search_replace(blocks) if blocks else [])
        if not edits:
            raise FileError("no edits given (use edits=[{search, replace}] or SEARCH/REPLACE blocks)")
        text, enc = self._decode(p.read_bytes())
        new = text
        for i, e in enumerate(edits, 1):
            s, r = e.get("search", ""), e.get("replace", "")
            if not s:
                raise FileError(f"edit {i}: empty search text")
            n = new.count(s)
            if n == 0:
                # tolerate CRLF/LF differences
                s2 = s.replace("\r\n", "\n")
                alt = new.replace("\r\n", "\n")
                if alt.count(s2) == 1:
                    new, s = alt, s2
                    n = 1
                else:
                    raise FileError(f"edit {i}: search text not found in {p.name}")
            if n > 1:
                raise FileError(f"edit {i}: search text occurs {n} times; make it unique")
            new = new.replace(s, r, 1)
        res = self.write_text(str(p), new, "overwrite", task_id, encoding="utf-8" if enc == "utf-8?" else enc)
        res["edits"] = len(edits)
        return res

    def mkdir(self, path, task_id="") -> dict:
        p = self._check(path, "write")
        if p.exists():
            return {"path": str(p), "created": False}
        self._ensure_parent(p / "x", task_id)  # records undo for the top-most created folder
        self._event(p, "dir_created", task_id)
        return {"path": str(p), "created": True}

    def move(self, src, dst, task_id="", overwrite=False) -> dict:
        s, d = self._check(src, "write"), self._check(dst, "write")
        if not s.exists():
            raise FileError(f"not found: {s}")
        if d.is_dir():
            d = d / s.name
        if d.exists() and not overwrite:
            raise FileError(f"destination exists: {d}")
        self._ensure_parent(d, task_id)
        shutil.move(str(s), str(d))
        uid = self.app.undo.record("file_move", f"moved {s} -> {d}", {"src": str(s), "dst": str(d)}, task_id)
        self._event(d, "moved", task_id, src=str(s), undo_id=uid)
        return {"src": str(s), "dst": str(d), "undo_id": uid}

    def copy(self, src, dst, task_id="") -> dict:
        s, d = self._check(src, "read"), self._check(dst, "write")
        if not s.exists():
            raise FileError(f"not found: {s}")
        if d.is_dir():
            d = d / s.name
        self._ensure_parent(d, task_id)
        if s.is_dir():
            if d.exists():
                raise FileError(f"destination exists: {d}")
            shutil.copytree(s, d)
            uid = self.app.undo.record("copy_tree", f"copied folder {s} -> {d}", {"path": str(d)}, task_id)
        else:
            pre = self.app.undo.before_write(str(d))
            shutil.copy2(s, d)
            uid = self.app.undo.after_write(str(d), pre, task_id)
        self._event(d, "copied", task_id, src=str(s), undo_id=uid)
        return {"src": str(s), "dst": str(d), "undo_id": uid}

    def delete(self, path, permanent=False, task_id="") -> dict:
        p = self._check(path, "delete")
        if not p.exists():
            raise FileError(f"not found: {p}")
        if permanent:
            shutil.rmtree(p) if p.is_dir() else p.unlink()
            self.app.audit.record("permanent_delete", path=str(p), task_id=task_id)
            self._event(p, "deleted_permanently", task_id)
            return {"path": str(p), "deleted": True, "reversible": False}
        uid = self.app.undo.quarantine(str(p), task_id)
        self._event(p, "deleted", task_id, undo_id=uid)
        return {"path": str(p), "deleted": True, "reversible": True, "undo_id": uid}

    def _undo_copy_tree(self, data, force):
        p = Path(data["path"])
        if p.exists():
            q = self.app.undo.trash / uuid.uuid4().hex[:12]
            q.mkdir()
            shutil.move(str(p), str(q / p.name))
        return f"removed copied folder {p} (kept in WONBA trash)"

    # ------------------------------------------------------------------ tools
    def register_tools(self, reg):
        S = {"type": "string"}

        def path_tool(name, desc, props, req, fn, op, extra_paths=None, cats=None):
            def assess(args, ctx):
                a = Assessment()
                for key, kop in [(req[0], op)] + list(extra_paths or []):
                    if args.get(key) is not None:
                        a.merge(self.assess(args[key], kop))
                for c in cats or ():
                    a.add(c, "")
                if len(a.categories) > 1:
                    a.categories.discard("read")
                return a
            reg.register(Tool(name, desc, {"type": "object", "properties": props, "required": req},
                              lambda a, c: fn(a, c), assess=assess, group="files",
                              summary=lambda a: f"{name}: " + ", ".join(str(a.get(k, "")) for k in req)))

        path_tool("fs_list", "List a folder (relative paths are inside the WONBA workspace).",
                  {"path": S, "pattern": S, "recursive": {"type": "boolean"}}, ["path"],
                  lambda a, c: self.list_dir(a["path"], a.get("pattern", "*"), a.get("recursive", False)), "read")
        path_tool("fs_read", "Read a text file.", {"path": S, "offset": {"type": "integer"}}, ["path"],
                  lambda a, c: self.read_text(a["path"], offset=a.get("offset", 0)), "read")
        path_tool("fs_write", "Create or overwrite a text file with the full content (mode: overwrite|create|append).",
                  {"path": S, "content": S, "mode": {"type": "string", "enum": ["overwrite", "create", "append"]}},
                  ["path", "content"],
                  lambda a, c: self.write_text(a["path"], a["content"], a.get("mode", "overwrite"), c.task_id), "write")
        path_tool("fs_edit", "Edit a file with exact search/replace pairs or aider-style SEARCH/REPLACE blocks.",
                  {"path": S, "edits": {"type": "array", "items": {"type": "object", "properties": {"search": S, "replace": S}}},
                   "blocks": S}, ["path"],
                  lambda a, c: self.edit(a["path"], a.get("edits"), a.get("blocks"), c.task_id), "write")
        path_tool("fs_mkdir", "Create a folder.", {"path": S}, ["path"], lambda a, c: self.mkdir(a["path"], c.task_id), "write")
        path_tool("fs_move", "Move or rename a file/folder (reversible).", {"src": S, "dst": S}, ["src", "dst"],
                  lambda a, c: self.move(a["src"], a["dst"], c.task_id), "write", [("dst", "write")])
        path_tool("fs_copy", "Copy a file/folder.", {"src": S, "dst": S}, ["src", "dst"],
                  lambda a, c: self.copy(a["src"], a["dst"], c.task_id), "read", [("dst", "write")])
        path_tool("fs_delete", "Delete a file/folder. Default: moved to WONBA trash (undoable). permanent=true is irreversible.",
                  {"path": S, "permanent": {"type": "boolean"}}, ["path"],
                  lambda a, c: self.delete(a["path"], a.get("permanent", False), c.task_id), "delete")
        path_tool("fs_search", "Find files by name pattern and/or text content.",
                  {"root": S, "pattern": S, "content": S}, ["root"],
                  lambda a, c: self.search(a["root"], a.get("pattern", "*"), a.get("content")), "read")
        path_tool("fs_info", "File/folder details incl. SHA-256.", {"path": S}, ["path"],
                  lambda a, c: self.info(a["path"]), "read")
