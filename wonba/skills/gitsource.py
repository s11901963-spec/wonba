"""Git transport for skill sources: the same files as the REST API, read over git's HTTPS protocol.

Used when GitHub's REST API refuses or rate-limits a repository request (60 requests an hour without a token);
git reads are not counted against that limit. Safety: a bare, shallow, blob-less fetch of one commit into a temporary
folder; nothing is checked out (no working tree, so no filters, hooks or symlinks are applied); files are read with
`git cat-file`; hooks are disabled and local-file protocols are refused unless `skills_engine.git_base` is a local
folder set by the user (tests). Nothing fetched is ever executed.
"""
from __future__ import annotations

import os
import re
import shutil
import subprocess
import tempfile
import threading
from pathlib import Path

SHA_RX = re.compile(r"^[0-9a-f]{40}$")


class GitError(Exception):
    pass


class GitSource:
    def __init__(self, base: str = "https://github.com", timeout: float = 120):
        self.base = (base or "https://github.com").rstrip("/")
        self.timeout = timeout
        self._dirs: dict[tuple, Path] = {}
        self._lock = threading.Lock()

    @staticmethod
    def available() -> bool:
        return shutil.which("git") is not None

    def _local(self) -> bool:
        return not re.match(r"^https?://", self.base)

    def url(self, repo: str) -> str:
        if not re.fullmatch(r"[\w.-]+/[\w.-]+", repo or ""):
            raise GitError(f"invalid repository name '{repo}'")
        return f"{self.base}/{repo}" + (".git" if self._local() else "")

    def _git(self, args: list, cwd: Path | None = None, binary: bool = False):
        env = {**os.environ, "GIT_TERMINAL_PROMPT": "0", "GIT_LFS_SKIP_SMUDGE": "1", "GIT_ASKPASS": "", "GIT_CONFIG_NOSYSTEM": "1"}
        base = ["git", "-c", "core.hooksPath=" + os.devnull, "-c", "core.symlinks=false", "-c", "credential.helper=",
                "-c", "protocol.file.allow=" + ("always" if self._local() else "never"), "-c", "protocol.ext.allow=never"]
        try:
            r = subprocess.run(base + args, cwd=str(cwd) if cwd else None, env=env, capture_output=True, timeout=self.timeout)
        except (OSError, subprocess.TimeoutExpired) as e:
            raise GitError(f"git failed: {e}") from e
        if r.returncode != 0:
            raise GitError("git " + args[0] + ": " + r.stderr.decode("utf-8", "replace").strip()[-300:])
        return r.stdout if binary else r.stdout.decode("utf-8", "replace")

    def ls_remote(self, repo: str, ref: str = "HEAD") -> str:
        """Commit id of a branch, tag or HEAD on the remote."""
        if SHA_RX.match(ref or ""):
            return ref
        out = self._git(["ls-remote", self.url(repo), ref or "HEAD"])
        for line in out.splitlines():
            sha, _, name = line.partition("\t")
            if SHA_RX.match(sha) and (name in (ref, f"refs/heads/{ref}", f"refs/tags/{ref}", "HEAD") or not ref):
                return sha
        raise GitError(f"no commit for {repo}@{ref}")

    def _fetch(self, repo: str, ref: str) -> tuple[Path, str]:
        sha = self.ls_remote(repo, ref)
        key = (repo, sha)
        with self._lock:
            if key in self._dirs and self._dirs[key].is_dir():
                return self._dirs[key], sha
        d = Path(tempfile.mkdtemp(prefix="wonba-skillgit-"))
        try:
            self._git(["init", "-q", "--bare", str(d)])
            self._git(["fetch", "-q", "--depth", "1", "--filter=blob:none", "--no-tags", self.url(repo), sha], cwd=d)
        except GitError:
            shutil.rmtree(d, ignore_errors=True)
            raise
        with self._lock:
            self._dirs[key] = d
        return d, sha

    def tree(self, repo: str, ref: str) -> tuple[list[dict], str]:
        """([{path, type: 'blob', size}], commit id) of a whole commit."""
        d, sha = self._fetch(repo, ref)
        out = []
        for line in self._git(["ls-tree", "-r", "-l", "--full-tree", sha], cwd=d).splitlines():
            meta, _, path = line.partition("\t")
            parts = meta.split()
            if len(parts) >= 4 and parts[1] == "blob":
                out.append({"path": path, "type": "blob", "size": int(parts[3]) if parts[3].isdigit() else 0})
        return out, sha

    def read(self, repo: str, ref: str, path: str) -> bytes:
        d, sha = self._fetch(repo, ref)
        if ".." in Path(path).parts:
            raise GitError("unsafe path")
        return self._git(["cat-file", "blob", f"{sha}:{path}"], cwd=d, binary=True)

    def cleanup(self):
        with self._lock:
            for d in self._dirs.values():
                shutil.rmtree(d, ignore_errors=True)
            self._dirs.clear()
