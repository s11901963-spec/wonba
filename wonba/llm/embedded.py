"""النموذج المدمج (built-in model): llama.cpp `llama-server` + GGUF weight files kept as FILES inside WONBA's data folder.

Nothing here needs an external app, an API key or a paid token:
- `<data_dir>/models/runtime/`  the official llama.cpp prebuilt release (downloaded once, or an existing binary path)
- `<data_dir>/models/weights/`  GGUF files (downloaded from Hugging Face, or imported offline from a file / USB)
- `<data_dir>/models/manifest.json`  what is installed (file, size, sha256, source, license)
The server is started lazily on 127.0.0.1 with a free port, health-checked, restarted if it dies and stopped on close.
Downloads go through the caller-supplied `guard` (WONBA's approval system: categories download + install), resume after
interruption (HTTP Range on a .part file) and are verified (size, sha256 when the source publishes it, GGUF magic).
Standard library only. Used by the local engine (providers.py) and by the web platform (wonba/saas).
"""
from __future__ import annotations

import atexit
import hashlib
import json
import os
import platform
import re
import shutil
import socket
import subprocess
import sys
import tarfile
import threading
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

TIERS = ("strong", "medium", "light", "fast")
TIER_AR = {"strong": "قوي", "medium": "متوسط", "light": "خفيف", "fast": "سريع"}
# the "max" level runs on the strong model with deep thinking switched on (same file, no second download)
GGUF_MAGIC = b"GGUF"
HF_BASE = "https://huggingface.co"
GITHUB_API = "https://api.github.com/repos/ggml-org/llama.cpp/releases/latest"

# Curated, permissively licensed (Apache-2.0) instruct models, Q4_K_M quantisation. Sizes are approximate (GB) and are
# used only for disk/RAM checks: the real size comes from the server and the sha256 from Hugging Face's X-Linked-Etag
# header (the published hash of the LFS file), unless `sha256` is filled in here. Verify with `wonba models embedded status`.
CATALOG = {
    # Strongest open models that run on a normal computer (checked on Hugging Face, December 2026).
    # Bigger open flagships (Kimi K3.1 Pro, DeepSeek V4 Pro: 1-3 trillion parameters) need a data
    # centre, so WONBA reaches them through a key instead (OrcaRouter), not as local files.
    "strong": {"label": "قوي", "repo": "unsloth/Qwen3.6-35B-A3B-GGUF", "file": "Qwen3.6-35B-A3B-UD-Q4_K_M.gguf",
               "size_gb": 22.1, "license": "Apache-2.0", "sha256": "", "min_ram_gb": 30, "ctx": 16384},
    "medium": {"label": "متوسط", "repo": "unsloth/Qwen3.5-9B-GGUF", "file": "Qwen3.5-9B-Q4_K_M.gguf",
               "size_gb": 5.7, "license": "Apache-2.0", "sha256": "", "min_ram_gb": 12, "ctx": 16384},
    "light": {"label": "خفيف", "repo": "unsloth/Qwen3.5-4B-GGUF", "file": "Qwen3.5-4B-Q4_K_M.gguf",
              "size_gb": 2.74, "license": "Apache-2.0", "sha256": "", "min_ram_gb": 6, "ctx": 8192},
    "fast": {"label": "سريع", "repo": "unsloth/Qwen3.5-2B-GGUF", "file": "Qwen3.5-2B-Q4_K_M.gguf",
             "size_gb": 1.28, "license": "Apache-2.0",
             "sha256": "aaf42c8b7c3cab2bf3d69c355048d4a0ee9973d48f16c731c0520ee914699223", "min_ram_gb": 0, "ctx": 8192},
}


_SPLIT = re.compile(r"-(\d{5})-of-(\d{5})\.gguf$", re.I)
_SPLIT_REST = re.compile(r"-(?!00001-)\d{5}-of-\d{5}\.gguf$", re.I)      # a split part other than the first


class EmbeddedError(Exception):
    pass


def pick_tier(ram_gb: float) -> str:
    """The strongest tier the machine's RAM can hold (weights + KV cache + the OS)."""
    for t in TIERS:
        if ram_gb >= CATALOG[t]["min_ram_gb"]:
            return t
    return "light"


def best_two(ram_gb: float) -> list:
    """The strongest model this machine can hold and the next one down (for ماكس and قوي)."""
    fit = [t for t in TIERS if ram_gb >= CATALOG[t]["min_ram_gb"]]
    return fit[:2] if fit else ["light"]


def machine_ram_gb() -> float:
    try:
        import psutil
        return psutil.virtual_memory().total / 2**30
    except Exception:
        try:
            return os.sysconf("SC_PAGE_SIZE") * os.sysconf("SC_PHYS_PAGES") / 2**30
        except Exception:
            return 8.0


def tier_for_size(size: int) -> str:
    """Tier of an imported .gguf by size: >12 GB is a 30B-class model, >4 GB a 9B-class one, >2 GB a 4B-class one."""
    return "strong" if size > 12 * 2**30 else "medium" if size > 4 * 2**30 else "light" if size > 2 * 2**30 else "fast"


# ------------------------------------------------------------------ release asset selection
def platform_key(system: str | None = None, machine: str | None = None) -> str:
    s = (system or platform.system()).lower()
    m = (machine or platform.machine()).lower()
    arm = m in ("arm64", "aarch64")
    return {"windows": "win-arm64" if arm else "win-x64", "linux": "ubuntu-arm64" if arm else "ubuntu-x64",
            "darwin": "macos-arm64" if arm else "macos-x64"}.get(s, "")


def asset_patterns(key: str, gpu: str = "cpu") -> list[str]:
    """Regexes (best first) for the official llama.cpp release asset names, e.g. llama-b6000-bin-win-cpu-x64.zip."""
    ext = r"\.(zip|tar\.gz)$"
    if key == "win-x64":
        order = (["vulkan-x64"] if gpu == "vulkan" else []) + ["cpu-x64", "avx2-x64", "vulkan-x64"]
        return [rf"-bin-win-{o}{ext}" for o in order]
    if key == "win-arm64":
        return [rf"-bin-win-cpu-arm64{ext}"]
    if key == "ubuntu-x64":
        return ([rf"-bin-ubuntu-vulkan-x64{ext}"] if gpu == "vulkan" else []) + [rf"-bin-ubuntu-x64{ext}"]
    if key == "ubuntu-arm64":
        return [rf"-bin-ubuntu-arm64{ext}"]
    if key in ("macos-arm64", "macos-x64"):
        return [rf"-bin-{key}{ext}"]
    return []


def pick_asset(assets: list, key: str, gpu: str = "cpu") -> dict | None:
    for pat in asset_patterns(key, gpu):
        for a in assets:
            if re.search(pat, a.get("name", "")):
                return a
    return None


def _is_loopback(url: str) -> bool:
    return bool(re.match(r"^https?://(127\.|localhost|\[::1\])", url or ""))


def _opener(url: str):
    return urllib.request.build_opener(urllib.request.ProxyHandler({})) if _is_loopback(url) else urllib.request.build_opener()


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def _sha256_file(path: Path, chunk: int = 1 << 20) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while True:
            b = f.read(chunk)
            if not b:
                break
            h.update(b)
    return h.hexdigest()


def _is_gguf(path: Path) -> bool:
    try:
        with open(path, "rb") as f:
            return f.read(4) == GGUF_MAGIC
    except OSError:
        return False


class EmbeddedModels:
    """Files + runtime + process for the built-in model. `guard(categories, summary, details)` raises PermissionError when refused."""

    def __init__(self, data_dir, guard=None, offline=None, audit=None, hf_base: str | None = None,
                 github_api: str | None = None, on_change=None, log=None, github_releases: str | None = None):
        self.root = Path(os.environ.get("WONBA_MODELS_DIR") or (Path(data_dir) / "models"))
        self.runtime_dir, self.weights_dir = self.root / "runtime", self.root / "weights"
        self.manifest_path = self.root / "manifest.json"
        self.guard = guard
        self.is_offline = offline or (lambda: False)
        self.audit = audit
        self.hf_base = (hf_base or os.environ.get("WONBA_HF_BASE") or HF_BASE).rstrip("/")
        self.github_api = github_api or os.environ.get("WONBA_LLAMA_RELEASE_API") or GITHUB_API
        # llama.cpp's numbered releases (v1.x) may carry no binaries; its prebuilt engines are on the bNNNN build
        # releases, so when "latest" has none for this machine the newest release that has one is used
        self.github_releases = github_releases or self.github_api.replace("/releases/latest", "/releases?per_page=40")
        self.on_change = on_change
        self.log = log or (lambda *a: None)
        self._lock = threading.RLock()
        self._procs: dict[str, dict] = {}        # tier -> {proc, port, started, restarts: [ts], stopping}
        self._ports: dict[str, int] = {}
        self._watch: threading.Thread | None = None
        self._closed = False
        atexit.register(self.stop)               # never leave an orphan llama-server behind
        self.watch_interval = 2.0
        self.progress: dict = {}                 # last download progress, read by UIs
        self.ctx_size = int(os.environ.get("WONBA_EMBEDDED_CTX") or 0)
        self.start_timeout = float(os.environ.get("WONBA_EMBEDDED_START_TIMEOUT") or 180)

    # ------------------------------------------------------------------ manifest
    def _load(self) -> dict:
        try:
            m = json.loads(self.manifest_path.read_text(encoding="utf-8"))
        except Exception:
            m = {}
        m.setdefault("runtime", {})
        m.setdefault("models", {})
        return m

    def _save(self, m: dict):
        self.root.mkdir(parents=True, exist_ok=True)
        tmp = self.manifest_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(m, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.manifest_path)

    def _rec(self, action: str, **kw):
        if self.audit is not None:
            try:
                self.audit.record(action, **kw)
            except Exception:
                pass

    def _changed(self):
        if self.on_change:
            try:
                self.on_change()
            except Exception:
                pass

    # ------------------------------------------------------------------ runtime binary
    def runtime_binary(self) -> Path | None:
        names = ("llama-server.exe", "llama-server") if os.name == "nt" else ("llama-server",)
        cand = []
        if os.environ.get("WONBA_LLAMA_SERVER"):
            cand.append(Path(os.environ["WONBA_LLAMA_SERVER"]))
        rt = self._load()["runtime"].get("binary")
        if rt:
            cand.append(Path(rt) if os.path.isabs(rt) else self.root / rt)
        for n in names:
            cand += sorted(self.runtime_dir.rglob(n)) if self.runtime_dir.exists() else []
        for c in cand:
            if c.is_file():
                return c
        return None

    def install_runtime(self, binary_path: str = "", gpu: str = "cpu", task_id: str = "") -> dict:
        """Register an existing llama-server binary, or download the official prebuilt release for this OS/CPU."""
        if binary_path:
            p = Path(binary_path).expanduser().resolve()
            if not p.is_file():
                return {"ok": False, "error": f"الملف غير موجود: {p}"}
            m = self._load()
            m["runtime"] = {"binary": str(p), "source": "existing-binary", "ts": int(time.time())}
            self._save(m)
            self._rec("embedded_runtime", source="existing", path=str(p))
            self._changed()
            return {"ok": True, "binary": str(p), "source": "existing-binary"}
        key = platform_key()
        if not key:
            return {"ok": False, "error": f"no official llama.cpp build for {platform.system()}/{platform.machine()}; pass --binary"}
        if self.is_offline():
            return {"ok": False, "error": "وضع عدم الاتصال مفعّل: التنزيل معطّل (استخدم --binary لمسار محرك موجود)"}
        try:
            rel = self._http_json(self.github_api)
            asset = pick_asset(rel.get("assets") or [], key, gpu)
            if not asset and self.github_releases != self.github_api:
                listed = self._http_json(self.github_releases)
                for r in listed if isinstance(listed, list) else []:
                    a = None if r.get("draft") else pick_asset(r.get("assets") or [], key, gpu)
                    if a:
                        rel, asset = r, a
                        break
            if not asset:
                return {"ok": False, "error": f"no matching asset for {key} in release {rel.get('tag_name')}"}
            self._ask({"download", "install"}, f"تنزيل وتثبيت محرك llama.cpp الرسمي ({asset['name']}, {asset.get('size', 0) // 2**20} MB)",
                      {"url": asset["browser_download_url"], "tag": rel.get("tag_name")}, task_id)
            digest = str(asset.get("digest") or "")
            sha = digest.split(":", 1)[1] if digest.startswith("sha256:") else ""
            self.runtime_dir.mkdir(parents=True, exist_ok=True)
            arch = self.root / "downloads" / asset["name"]
            self._download(asset["browser_download_url"], arch, sha256=sha, expected_size=int(asset.get("size") or 0),
                           label="runtime")
            dest = self.runtime_dir / (rel.get("tag_name") or "release")
            if dest.exists():
                shutil.rmtree(dest)
            dest.mkdir(parents=True)
            self._extract(arch, dest)
            binp = next((p for n in (("llama-server.exe",) if os.name == "nt" else ("llama-server",))
                         for p in sorted(dest.rglob(n)) if p.is_file()), None)
            if binp is None:
                shutil.rmtree(dest, ignore_errors=True)
                return {"ok": False, "error": "llama-server not found inside the downloaded archive"}
            if os.name != "nt":
                binp.chmod(binp.stat().st_mode | 0o755)
            m = self._load()
            m["runtime"] = {"binary": str(binp.relative_to(self.root)), "source": asset["browser_download_url"],
                            "tag": rel.get("tag_name"), "sha256": sha or _sha256_file(arch), "asset": asset["name"],
                            "license": "MIT", "ts": int(time.time())}
            self._save(m)
            arch.unlink(missing_ok=True)
            self._rec("embedded_runtime", source=asset["browser_download_url"], tag=rel.get("tag_name"))
            self._changed()
            return {"ok": True, "binary": str(binp), "tag": rel.get("tag_name"), "asset": asset["name"]}
        except PermissionError as e:
            return {"ok": False, "denied": True, "error": str(e)}
        except EmbeddedError as e:
            return {"ok": False, "error": str(e)}

    @staticmethod
    def _extract(arch: Path, dest: Path):
        root = dest.resolve()

        def safe(name: str) -> Path:
            t = (dest / name).resolve()
            if root != t and root not in t.parents:
                raise EmbeddedError(f"unsafe path in archive: {name}")
            return t
        if str(arch).endswith(".zip"):
            with zipfile.ZipFile(arch) as z:
                for n in z.namelist():
                    safe(n)
                z.extractall(dest)
        else:
            with tarfile.open(arch) as t:
                for mem in t.getmembers():
                    safe(mem.name)
                    if mem.issym() or mem.islnk():
                        safe(os.path.join(os.path.dirname(mem.name), mem.linkname))
                t.extractall(dest)

    # ------------------------------------------------------------------ weights
    def installed(self) -> dict:
        """tier -> record. GGUF files copied into weights/ by hand (USB, package) are adopted automatically."""
        m = self._load()
        known = {v["file"] for v in m["models"].values()}
        changed = False
        for t in list(m["models"]):
            if not (self.weights_dir / m["models"][t]["file"]).is_file():
                m["models"].pop(t)
                changed = True
        if self.weights_dir.is_dir():
            for f in sorted(self.weights_dir.glob("*.gguf")):
                if f.name in known or _SPLIT_REST.search(f.name) or not _is_gguf(f):
                    continue            # parts 2..N of a split model belong to part 1
                t = next((x for x in TIERS if CATALOG[x]["file"].lower() == f.name.lower()), tier_for_size(f.stat().st_size))
                if t not in m["models"]:
                    m["models"][t] = {"file": f.name, "size": f.stat().st_size, "sha256": "", "source": "local-file",
                                      "license": "", "ts": int(time.time())}
                    changed = True
        if changed:
            self._save(m)
        return m["models"]

    def install_model(self, tier: str, task_id: str = "") -> dict:
        if tier not in CATALOG:
            return {"ok": False, "error": f"tier must be one of {TIERS}"}
        c = CATALOG[tier]
        url = f"{self.hf_base}/{c['repo']}/resolve/main/{c['file']}"
        try:
            self._ask({"download"}, f"تنزيل نموذج {c['label']} ({c['repo']} / {c['file']}، ≈{c['size_gb']} GB، ترخيص {c['license']})",
                      {"url": url, "tier": tier}, task_id)
            self.weights_dir.mkdir(parents=True, exist_ok=True)
            dest = self.weights_dir / c["file"]
            info = self._download(url, dest, sha256=c.get("sha256", ""), label=tier, require_gguf=True)
        except PermissionError as e:
            return {"ok": False, "denied": True, "error": str(e)}
        except EmbeddedError as e:
            return {"ok": False, "error": str(e)}
        m = self._load()
        m["models"][tier] = {"file": c["file"], "size": info["size"], "sha256": info["sha256"], "source": url,
                             "license": c["license"], "sha256_source": info["sha256_source"], "ts": int(time.time())}
        self._save(m)
        self._rec("embedded_model_installed", tier=tier, file=c["file"], size=info["size"], sha256=info["sha256"])
        self._changed()
        return {"ok": True, "tier": tier, "file": c["file"], "size": info["size"], "sha256": info["sha256"],
                "sha256_verified_against": info["sha256_source"]}

    def import_model(self, path: str, tier: str = "") -> dict:
        """Offline: copy a user-supplied .gguf into the models folder (no network, no approval needed: a local copy)."""
        src = Path(path).expanduser()
        if not src.is_file():
            return {"ok": False, "error": f"الملف غير موجود: {src}"}
        if not _is_gguf(src):
            return {"ok": False, "error": "الملف ليس بصيغة GGUF صالحة (لا يبدأ بـ GGUF)"}
        size = src.stat().st_size
        tier = tier or next((x for x in TIERS if CATALOG[x]["file"].lower() == src.name.lower()), tier_for_size(size))
        if tier not in TIERS:
            return {"ok": False, "error": f"tier must be one of {TIERS}"}
        self.weights_dir.mkdir(parents=True, exist_ok=True)
        dest = self.weights_dir / re.sub(r"[^A-Za-z0-9._-]", "_", src.name)
        if dest.resolve() != src.resolve():
            tmp = dest.with_suffix(dest.suffix + ".part")
            shutil.copyfile(src, tmp)
            os.replace(tmp, dest)
        sha = _sha256_file(dest)
        m = self._load()
        m["models"][tier] = {"file": dest.name, "size": dest.stat().st_size, "sha256": sha, "source": "import",
                             "license": "", "ts": int(time.time())}
        self._save(m)
        self._rec("embedded_model_imported", tier=tier, file=dest.name, size=dest.stat().st_size, sha256=sha)
        self._changed()
        return {"ok": True, "tier": tier, "file": dest.name, "size": dest.stat().st_size, "sha256": sha}

    def _resolve_source(self, source: str) -> tuple[str, list[tuple[str, str]]]:
        """source -> (repo label, [(url, file name)]). Accepts `owner/repo`, `owner/repo/file.gguf`, a Hugging Face
        file link, or any direct https link to a .gguf (GitHub release, your own server). Split models (-00001-of-0000N)
        bring all their parts."""
        src = source.strip()
        if src.startswith("hf:"):
            src = src[3:]
        m = re.match(r"^https://huggingface\.co/([\w.-]+/[\w.-]+)/(?:blob|resolve)/([\w.-]+)/(.+\.gguf)(?:\?.*)?$", src, re.I)
        if m:
            repo, rev, fn = m.groups()
            src = f"{repo}/{fn}@{rev}"
        elif src.startswith(("https://", "http://")):
            fn = src.split("?", 1)[0].rsplit("/", 1)[-1]
            if not fn.lower().endswith(".gguf"):
                raise EmbeddedError("الرابط يجب أن ينتهي بملف .gguf")
            if src.startswith("http://") and not _is_loopback(src):
                raise EmbeddedError("روابط http غير مقبولة إلا على الجهاز نفسه؛ استخدم https")
            return fn, self._parts(src, fn)
        rev = "main"
        if "@" in src:
            src, rev = src.rsplit("@", 1)
        bits = src.split("/")
        if len(bits) < 2 or not all(re.fullmatch(r"[\w.-]+", b) for b in bits):
            raise EmbeddedError("صيغة المصدر: owner/repo أو owner/repo/file.gguf أو رابط https لملف .gguf")
        repo = "/".join(bits[:2])
        files = [f for f in ("/".join(bits[2:]),) if f]
        if not files:                                       # repo only: pick the Q4_K_M quant (best size/quality), else the smallest
            info = self._http_json(f"{self.hf_base}/api/models/{repo}")
            ggufs = sorted(x["rfilename"] for x in info.get("siblings", []) if x.get("rfilename", "").lower().endswith(".gguf"))
            if not ggufs:
                raise EmbeddedError(f"لا توجد ملفات GGUF في {repo}")
            first = [g for g in ggufs if not _SPLIT_REST.search(g)]
            files = [next((g for g in first if "q4_k_m" in g.lower()), first[0])]
        fn = files[0]
        url = f"{self.hf_base}/{repo}/resolve/{rev}/{fn}"
        return repo, self._parts(url, fn.rsplit("/", 1)[-1])

    @staticmethod
    def _parts(url: str, fn: str) -> list[tuple[str, str]]:
        m = _SPLIT.search(fn)
        if not m or m.group(1) != "00001":
            return [(url, fn)]
        n = int(m.group(2))
        out = []
        for i in range(1, n + 1):
            tag = f"-{i:05d}-of-{n:05d}.gguf"
            out.append((url[: -len(m.group(0))] + tag, fn[: -len(m.group(0))] + tag))
        return out

    def import_url(self, source: str, tier: str = "", sha256: str = "", task_id: str = "") -> dict:
        """Download any GGUF model (Hugging Face repo/file, GitHub release link, your own https link) into the models
        folder after the usual approval, resumable, verified, split parts included, and register it on a tier."""
        try:
            label, parts = self._resolve_source(source)
            self._ask({"download"}, f"تنزيل نموذج مخصّص ({label}، {len(parts)} ملف)", {"urls": [u for u, _ in parts], "tier": tier}, task_id)
            self.weights_dir.mkdir(parents=True, exist_ok=True)
            total = 0
            first_hash = ""
            for i, (url, fn) in enumerate(parts):
                safe = re.sub(r"[^A-Za-z0-9._-]", "_", fn)
                info = self._download(url, self.weights_dir / safe, sha256=sha256 if len(parts) == 1 else "",
                                      label=f"{label} {i + 1}/{len(parts)}", require_gguf=True)
                total += info["size"]
                first_hash = first_hash or info["sha256"]
        except PermissionError as e:
            return {"ok": False, "denied": True, "error": str(e)}
        except EmbeddedError as e:
            return {"ok": False, "error": str(e)}
        main = re.sub(r"[^A-Za-z0-9._-]", "_", parts[0][1])
        tier = tier or tier_for_size(total)
        if tier not in TIERS:
            return {"ok": False, "error": f"tier must be one of {TIERS}"}
        m = self._load()
        m["models"][tier] = {"file": main, "size": total, "sha256": first_hash, "source": parts[0][0], "parts": len(parts),
                             "license": "", "ts": int(time.time())}
        self._save(m)
        self._rec("embedded_model_imported", tier=tier, file=main, size=total, parts=len(parts))
        self._changed()
        return {"ok": True, "tier": tier, "file": main, "size": total, "parts": len(parts), "sha256": first_hash}

    def remove_model(self, tier: str) -> dict:
        m = self._load()
        rec = m["models"].pop(tier, None)
        if not rec:
            return {"ok": False, "error": "not installed"}
        self.stop(tier)
        (self.weights_dir / rec["file"]).unlink(missing_ok=True)
        sp = _SPLIT.search(rec["file"])
        if sp:
            for i in range(2, int(sp.group(2)) + 1):
                (self.weights_dir / (rec["file"][: -len(sp.group(0))] + f"-{i:05d}-of-{sp.group(2)}.gguf")).unlink(missing_ok=True)
        self._save(m)
        self._changed()
        return {"ok": True}

    # ------------------------------------------------------------------ approvals + downloads
    def _ask(self, cats: set, summary: str, details: dict, task_id: str = ""):
        if self.is_offline():
            raise PermissionError("وضع عدم الاتصال مفعّل: التنزيل معطّل")
        if self.guard is not None:
            self.guard(cats, summary, details, task_id)

    def _http_json(self, url: str) -> dict:
        hdrs = {"Accept": "application/json", "User-Agent": "WONBA-embedded"}
        if url.startswith("https://api.github.com/") and os.environ.get("GITHUB_TOKEN"):
            hdrs["Authorization"] = "Bearer " + os.environ["GITHUB_TOKEN"]
        req = urllib.request.Request(url, headers=hdrs)
        try:
            with _opener(url).open(req, timeout=30) as r:
                return json.loads(r.read().decode("utf-8"))
        except Exception as e:  # noqa: BLE001
            raise EmbeddedError(f"cannot fetch {url}: {e}") from e

    def _download(self, url: str, dest: Path, sha256: str = "", expected_size: int = 0, label: str = "",
                  require_gguf: bool = False) -> dict:
        """Resumable download to dest (.part kept on failure), verified; returns {size, sha256, sha256_source}."""
        dest.parent.mkdir(parents=True, exist_ok=True)
        part = dest.with_suffix(dest.suffix + ".part")
        have = part.stat().st_size if part.exists() else 0
        headers = {"User-Agent": "WONBA-embedded"}
        if have:
            headers["Range"] = f"bytes={have}-"
        try:
            resp = _opener(url).open(urllib.request.Request(url, headers=headers), timeout=60)
        except urllib.error.HTTPError as e:
            if e.code == 416 and have:                     # already complete on disk
                resp = None
            else:
                raise EmbeddedError(f"HTTP {e.code} from {url}") from e
        except Exception as e:  # noqa: BLE001
            raise EmbeddedError(f"cannot reach {url}: {getattr(e, 'reason', e)}") from e
        etag = ""
        total = 0
        if resp is not None:
            with resp:
                code = resp.status
                etag = (resp.headers.get("X-Linked-Etag") or "").strip('"')
                clen = int(resp.headers.get("Content-Length") or 0)
                if code == 206:
                    m = re.search(r"/(\d+)$", resp.headers.get("Content-Range", ""))
                    total = int(m.group(1)) if m else have + clen
                    mode = "ab"
                else:                                       # server ignored Range (or fresh start): restart the file
                    have, total, mode = 0, clen, "wb"
                done = have
                try:
                    with open(part, mode) as f:
                        while True:
                            chunk = resp.read(1 << 20)
                            if not chunk:
                                break
                            f.write(chunk)
                            done += len(chunk)
                            self.progress = {"label": label, "done": done, "total": total, "ts": time.time()}
                except Exception as e:  # noqa: BLE001
                    raise EmbeddedError(f"download interrupted at {done} bytes ({type(e).__name__}); run it again to resume") from e
                if total and done != total:
                    raise EmbeddedError(f"download interrupted at {done}/{total} bytes; run it again to resume")
        size = part.stat().st_size
        want = expected_size or total
        if want and size != want:
            part.unlink(missing_ok=True)
            raise EmbeddedError(f"size mismatch: got {size}, expected {want}")
        got = _sha256_file(part)
        expect, src = (sha256.lower(), "catalog/release") if sha256 else \
                      (etag.lower(), "huggingface X-Linked-Etag") if re.fullmatch(r"[0-9a-fA-F]{64}", etag or "") else ("", "none published")
        if expect and got != expect:
            part.unlink(missing_ok=True)
            raise EmbeddedError(f"sha256 mismatch (got {got[:16]}…, expected {expect[:16]}…): the file was deleted")
        if require_gguf and not _is_gguf(part):
            part.unlink(missing_ok=True)
            raise EmbeddedError("the downloaded file is not a GGUF model")
        os.replace(part, dest)
        return {"size": size, "sha256": got, "sha256_source": src}

    # ------------------------------------------------------------------ status
    def status(self) -> dict:
        inst = self.installed()
        ram = machine_ram_gb()
        binp = self.runtime_binary()
        procs = {t: {"running": self._alive(t), "port": self._procs[t]["port"]} for t in self._procs}
        return {"root": str(self.root), "runtime": {"installed": binp is not None, "binary": str(binp or ""),
                                                    **{k: v for k, v in self._load()["runtime"].items() if k in ("tag", "source")}},
                "ram_gb": round(ram, 1), "recommended_tier": pick_tier(ram), "recommended_pair": best_two(ram),
                "models": {t: {**v, "label": TIER_AR[t], "running": procs.get(t, {}).get("running", False)} for t, v in inst.items()},
                "catalog": {t: {k: c[k] for k in ("label", "repo", "file", "size_gb", "license", "min_ram_gb")} for t, c in CATALOG.items()},
                "ready": binp is not None and bool(inst), "processes": procs, "progress": self.progress}

    def ready(self) -> bool:
        return self.runtime_binary() is not None and bool(self.installed())

    def tier_for_level(self, level: str = "") -> str:
        """The local model a level uses: ماكس the strongest installed one, قوي the second strongest, then down to the
        smallest for خفيف and سريع. With one model installed every level uses it."""
        inst = self.installed()
        have = [t for t in TIERS if t in inst]                       # strongest first
        if not have:
            return ""
        slot = {"max": 0, "strong": 1, "medium": 1, "light": len(have) - 1, "fast": len(have) - 1}.get(level or "", -1)
        if slot < 0:
            return self.default_tier()
        return have[min(slot, len(have) - 1)]

    def default_tier(self) -> str:
        inst = self.installed()
        pref = pick_tier(machine_ram_gb())
        order = TIERS[TIERS.index(pref):] + TIERS[:TIERS.index(pref)][::-1]      # best that fits, then smaller, then larger
        return next((t for t in order if t in inst), "")

    # ------------------------------------------------------------------ process management
    def base_url(self, tier: str = "") -> str:
        """The URL the tier will be served on (the port is reserved now, the process starts lazily on first use)."""
        tier = tier or self.default_tier() or "medium"
        with self._lock:
            ent = self._procs.get(tier)
            port = ent["port"] if ent else self._ports.setdefault(tier, _free_port())
        return f"http://127.0.0.1:{port}/v1"

    def _alive(self, tier: str) -> bool:
        ent = self._procs.get(tier)
        return bool(ent and ent["proc"].poll() is None)

    def _healthy(self, port: int) -> bool:
        try:
            with _opener("http://127.0.0.1").open(urllib.request.Request(f"http://127.0.0.1:{port}/health"), timeout=3) as r:
                return r.status == 200
        except Exception:
            return False

    def ensure_running(self, tier: str = "") -> str:
        """Start (or restart) llama-server for the tier and wait until it is healthy. Returns its /v1 base URL."""
        tier = tier or self.default_tier()
        with self._lock:
            if self._closed:
                raise EmbeddedError("النموذج المدمج متوقف (التطبيق يُغلق)")
            inst = self.installed()
            if not tier or tier not in inst:
                raise EmbeddedError("لا يوجد نموذج مدمج مثبّت: شغّل `wonba models embedded install` أو `wonba models import <ملف.gguf>`")
            binp = self.runtime_binary()
            if binp is None:
                raise EmbeddedError("محرك llama.cpp غير مثبّت: شغّل `wonba models embedded install`")
            ent = self._procs.get(tier)
            if ent and ent["proc"].poll() is None and self._healthy(ent["port"]):
                return f"http://127.0.0.1:{ent['port']}/v1"
            if ent and ent["proc"].poll() is None:                 # alive but not healthy yet (loading) or hung
                if time.time() - ent["started"] < self.start_timeout:
                    self._wait_healthy(tier, ent["proc"], ent["port"])
                    return f"http://127.0.0.1:{ent['port']}/v1"
                self._kill(ent["proc"])
            return self._spawn(tier, binp, self.weights_dir / inst[tier]["file"])

    def _spawn(self, tier: str, binp: Path, gguf: Path) -> str:
        last = None
        for attempt in range(3):
            prev = (self._procs.get(tier) or {}).get("port")
            port = (prev or self._ports.pop(tier, None)) if attempt == 0 else None
            port = port or _free_port()
            cmd = [str(binp), "-m", str(gguf), "--host", "127.0.0.1", "--port", str(port), "-a", f"wonba-{tier}"]
            ctx = self.ctx_size or CATALOG[tier]["ctx"]
            cmd += ["-c", str(ctx), "--offline"]
            env = dict(os.environ)
            env["LD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [str(binp.parent), env.get("LD_LIBRARY_PATH", "")]))
            env["DYLD_LIBRARY_PATH"] = os.pathsep.join(filter(None, [str(binp.parent), env.get("DYLD_LIBRARY_PATH", "")]))
            for k in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY"):
                env.pop(k, None)
            kw = {"creationflags": 0x08000000} if os.name == "nt" else {"start_new_session": True}
            logf = open(self.root / f"server-{tier}.log", "ab")
            try:
                proc = subprocess.Popen(cmd, cwd=str(binp.parent), env=env, stdin=subprocess.DEVNULL, stdout=logf,
                                        stderr=subprocess.STDOUT, **kw)
            except OSError as e:
                raise EmbeddedError(f"cannot start {binp}: {e}") from e
            finally:
                logf.close()
            ent = self._procs.get(tier, {})
            self._procs[tier] = {"proc": proc, "port": port, "started": time.time(), "stopping": False,
                                 "restarts": ent.get("restarts", [])}
            try:
                self._wait_healthy(tier, proc, port)
                self._ensure_watchdog()
                self._rec("embedded_started", tier=tier, port=port)
                return f"http://127.0.0.1:{port}/v1"
            except EmbeddedError as e:
                last = e
                self._kill(proc)
        raise last or EmbeddedError("llama-server did not start")

    def _wait_healthy(self, tier: str, proc, port: int):
        end = time.time() + self.start_timeout
        while time.time() < end:
            if proc.poll() is not None:
                raise EmbeddedError(f"llama-server exited with code {proc.returncode}; see {self.root / ('server-' + tier + '.log')}")
            if self._healthy(port):
                return
            time.sleep(0.2)
        raise EmbeddedError("llama-server did not become healthy in time")

    @staticmethod
    def _kill(proc):
        if proc.poll() is None:
            try:                                  # children first: nothing may keep the port or the model in memory
                import psutil
                for ch in psutil.Process(proc.pid).children(recursive=True):
                    try:
                        ch.kill()
                    except psutil.Error:
                        pass
            except Exception:  # noqa: BLE001
                pass
            try:
                proc.terminate()
                proc.wait(timeout=8)
            except Exception:
                try:
                    proc.kill()
                    proc.wait(timeout=5)
                except Exception:
                    pass

    def _ensure_watchdog(self):
        if self._watch and self._watch.is_alive():
            return
        self._watch = threading.Thread(target=self._watchdog, daemon=True, name="wonba-embedded-watchdog")
        self._watch.start()

    def _watchdog(self):
        """Auto-restart a server that died (max 3 restarts per 5 minutes per tier; deliberate stops are respected)."""
        while not self._closed:
            time.sleep(self.watch_interval)
            for tier in list(self._procs):
                with self._lock:
                    ent = self._procs.get(tier)
                    if self._closed or not ent or ent["stopping"] or ent["proc"].poll() is None:
                        continue
                    now = time.time()
                    ent["restarts"] = [t for t in ent["restarts"] if now - t < 300]
                    if len(ent["restarts"]) >= 3:
                        continue
                    ent["restarts"].append(now)
                    self._rec("embedded_restart", tier=tier, code=ent["proc"].returncode)
                    try:
                        self.ensure_running(tier)
                    except Exception as e:  # noqa: BLE001
                        self.log(f"embedded restart failed: {e}")

    def start(self, tier: str = "") -> dict:
        try:
            url = self.ensure_running(tier)
            return {"ok": True, "base_url": url, "tier": tier or self.default_tier()}
        except EmbeddedError as e:
            return {"ok": False, "error": str(e)}

    def stop(self, tier: str = "") -> dict:
        with self._lock:
            stopped = []
            for t in ([tier] if tier else list(self._procs)):
                ent = self._procs.get(t)
                if ent:
                    ent["stopping"] = True
                    self._kill(ent["proc"])
                    self._procs.pop(t, None)
                    stopped.append(t)
            return {"ok": True, "stopped": stopped}

    def close(self):
        self._closed = True
        self.stop()
