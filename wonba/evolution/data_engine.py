"""Training data engine (System 3.3): approved sources only -> cleaning -> exact and near-duplicate removal -> quality
filter -> contamination check against every frozen evaluation item -> secret and personal-data scan -> fixed
train/validation/test splits with sha256 hashes -> a manifest that records every source with its license.

Sources and their rules
  ready-made   open datasets found by `datasets.search` with an accepted license, read at a pinned revision
  generated    WONBA's own generated tasks (scripts/train/make_dataset.py), never the frozen suite items
  verified     proven examples kept by WONBA (only rows marked verified)
  traces       execution traces, only those the user approved (approved: true)
  conversations  private conversations: ONLY when the user switched on `training.use_conversations` (default off)

A dataset in which the final scan still finds a secret or personal data is marked blocked, and training refuses a
blocked dataset. Rows with secrets or personal data are removed before that and counted by kind.
"""
from __future__ import annotations

import ast
import hashlib
import json
import re
import time
import zlib
from pathlib import Path

from ..core.redact import _PATTERNS as SECRET_PATTERNS

TOOL_SYSTEM = "You are WONBA, an assistant that does real work through tools. Call the one tool that fits the request first."
OPT_IN_SETTING = "training.use_conversations"
NAME_RX = re.compile(r"^[A-Za-z_][A-Za-z0-9_.\-]{0,63}$")

# ------------------------------------------------------------------ sensitive data
EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@([A-Za-z0-9\-]+\.)+[A-Za-z]{2,}\b")
SAFE_EMAIL = re.compile(r"@(?:[A-Za-z0-9\-]+\.)*(example\.(com|org|net)|[A-Za-z0-9\-]+\.(example|test|invalid|localhost))\b", re.I)
PHONE = [re.compile(r"(?<![\w+])\+\d{1,3}[\s.\-]?\(?\d{1,4}\)?(?:[\s.\-]?\d{2,4}){2,4}\b"),
         re.compile(r"(?<![\w\-])\(?\b\d{3}\)?[\s.\-]\d{3}[\s.\-]\d{4}\b")]
SSN = re.compile(r"\b\d{3}-\d{2}-\d{4}\b")
JSON_SECRET = re.compile(r'(?i)"(password|passwd|pwd|secret|api[_-]?key|access[_-]?token|auth[_-]?token|client[_-]?secret)"\s*:\s*"([^"]{3,})"')
CARD = re.compile(r"\b(?:\d[ \-]?){13,19}\b")
IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?: ?[A-Z0-9]{4}){3,7}(?: ?[A-Z0-9]{1,3})?\b")


def _luhn(digits: str) -> bool:
    s, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d = d * 2 - 9 if d > 4 else d * 2
        s += d
        alt = not alt
    return s % 10 == 0


def scan_sensitive(text: str) -> list[str]:
    """Kinds of secrets and personal data found in a text ([] when clean)."""
    found = []
    for rx, label in SECRET_PATTERNS:
        if rx.search(text):
            found.append("secret:" + (re.search(r"REDACTED:?([a-z\-]*)", label).group(1) or "credential"))
    if JSON_SECRET.search(text):
        found.append("secret:credential")
    for m in EMAIL.finditer(text):
        if not SAFE_EMAIL.search(m.group(0)):
            found.append("pii:email")
            break
    if any(rx.search(text) for rx in PHONE):
        found.append("pii:phone")
    if SSN.search(text):
        found.append("pii:national-id")
    for m in CARD.finditer(text):
        d = re.sub(r"\D", "", m.group(0))
        if 13 <= len(d) <= 19 and _luhn(d) and len(set(d)) > 1:
            found.append("pii:card-number")
            break
    if IBAN.search(text):
        found.append("pii:iban")
    return sorted(set(found))


# ------------------------------------------------------------------ reading ready-made formats
def read_rows(path: Path, limit: int = 0) -> list[dict]:
    """Rows of a .json, .jsonl or .parquet file."""
    p = Path(path)
    if p.suffix == ".parquet":
        import pyarrow.parquet as pq
        t = pq.read_table(p)
        rows = t.slice(0, limit).to_pylist() if limit else t.to_pylist()
        return rows
    text = p.read_text(encoding="utf-8")
    if p.suffix == ".jsonl" or (text.lstrip()[:1] == "{" and "\n{" in text):
        out = []
        for line in text.splitlines():
            if line.strip():
                try:
                    out.append(json.loads(line))
                except ValueError:
                    continue
            if limit and len(out) >= limit:
                break
        return out
    data = json.loads(text)
    if isinstance(data, dict):
        for k in ("data", "train", "rows", "examples"):
            if isinstance(data.get(k), list):
                data = data[k]
                break
    rows = data if isinstance(data, list) else []
    return rows[:limit] if limit else rows


def _loads(v):
    if isinstance(v, (list, dict)):
        return v
    if not isinstance(v, str) or not v.strip():
        return None
    try:
        return json.loads(v)
    except ValueError:
        try:
            return ast.literal_eval(v)
        except (ValueError, SyntaxError):
            return None


TYPE_MAP = {"str": "string", "string": "string", "int": "integer", "integer": "integer", "float": "number", "number": "number",
            "bool": "boolean", "boolean": "boolean", "list": "array", "array": "array", "dict": "object", "object": "object"}


def _param_type(t) -> str:
    s = str(t or "string").lower()
    if s.startswith(("list", "array", "tuple")):
        return "array"
    if s.startswith(("dict", "object", "mapping")):
        return "object"
    head = re.split(r"[\s,\[\]|]", s)[0]
    return TYPE_MAP.get(head, "string")


def norm_tool(t) -> dict | None:
    """A tool as an OpenAI-style function definition with a JSON-schema 'parameters'."""
    t = _loads(t) if not isinstance(t, dict) else t
    if not isinstance(t, dict):
        return None
    f = t.get("function") if isinstance(t.get("function"), dict) else t
    name = f.get("name")
    if not isinstance(name, str) or not NAME_RX.match(name):
        return None
    params = _loads(f.get("parameters")) if f.get("parameters") is not None else {}
    if not isinstance(params, dict):
        return None
    if params.get("type") != "object" or not isinstance(params.get("properties", {}), dict):
        props, req = {}, []
        for k, v in params.items():          # {"symbol": {"type": "str", "description": "...", "default": "AAPL"}}
            if not isinstance(v, dict):
                return None
            props[k] = {"type": _param_type(v.get("type")), "description": str(v.get("description", ""))[:300]}
            if "default" not in v and "optional" not in str(v.get("type", "")).lower():
                req.append(k)
        params = {"type": "object", "properties": props, "required": req}
    return {"type": "function", "function": {"name": name, "description": str(f.get("description", ""))[:500], "parameters": params}}


def _call(obj) -> dict | None:
    obj = _loads(obj) if not isinstance(obj, dict) else obj
    if isinstance(obj, list) and obj:
        obj = obj[0]
    if not isinstance(obj, dict):
        return None
    f = obj.get("function") if isinstance(obj.get("function"), dict) else obj
    name, args = f.get("name"), f.get("arguments", f.get("parameters", {}))
    args = _loads(args) if not isinstance(args, dict) else args
    if args is None:
        args = {}
    if not isinstance(name, str) or not isinstance(args, dict):
        return None
    return {"name": name, "arguments": args}


def _py_call(text: str) -> dict | None:
    """'[get_weather(city="Paris")]' -> {'name': 'get_weather', 'arguments': {'city': 'Paris'}}."""
    try:
        node = ast.parse(text.strip(), mode="eval").body
    except SyntaxError:
        return None
    if isinstance(node, ast.List) and node.elts:
        node = node.elts[0]
    if not isinstance(node, ast.Call) or not isinstance(node.func, (ast.Name, ast.Attribute)):
        return None
    name = node.func.id if isinstance(node.func, ast.Name) else ast.unparse(node.func)
    try:
        args = {k.arg: ast.literal_eval(k.value) for k in node.keywords if k.arg}
    except ValueError:
        return None
    return {"name": name, "arguments": args}


TOOL_CALL_RX = re.compile(r"<tool_call>\s*(.*?)\s*</tool_call>", re.S)


def _tools_from_text(text: str) -> list:
    m = re.search(r"<tools>\s*(.*?)\s*</tools>", text or "", re.S)
    if m:
        v = _loads(m.group(1))
        if isinstance(v, list):
            return v
        objs = [_loads(x) for x in re.findall(r"\{.*?\}(?=\s*\{|\s*$)", m.group(1), re.S)]
        return [o for o in objs if isinstance(o, dict)]
    # glaive: "SYSTEM: ... functions. Use them if required -\n{...}\n{...}"
    body = (text or "").split("-", 1)[1] if "Use them if required" in (text or "") else ""
    out, depth, start = [], 0, None
    for i, ch in enumerate(body):
        if ch == "{":
            if depth == 0:
                start = i
            depth += 1
        elif ch == "}" and depth:
            depth -= 1
            if depth == 0 and start is not None:
                v = _loads(body[start:i + 1])
                if isinstance(v, dict):
                    out.append(v)
    return out


def to_example(row: dict) -> dict | None:
    """{'tools', 'user', 'call'} from one row of a known tool-calling format, or None."""
    if not isinstance(row, dict):
        return None
    tools, user, call = None, None, None
    if "query" in row and "answers" in row and "tools" in row:                       # xLAM style
        tools, user, call = _loads(row["tools"]), row.get("query"), _call(row["answers"])
    elif isinstance(row.get("messages"), list):                                     # OpenAI style
        tools = _loads(row.get("tools"))
        msgs = row["messages"]
        u = next((m for m in msgs if isinstance(m, dict) and m.get("role") == "user"), None)
        if u is not None:
            user = u.get("content")
            after = msgs[msgs.index(u) + 1:] if u in msgs else []
            a = next((m for m in after if isinstance(m, dict) and m.get("role") == "assistant"), None)
            if a is not None and a.get("tool_calls"):
                call = _call(a["tool_calls"][0])
            elif a is not None and isinstance(a.get("content"), str):
                m = TOOL_CALL_RX.search(a["content"])
                call = _call(m.group(1)) if m else None
    elif isinstance(row.get("conversations"), list):                                # ShareGPT / Hermes / ToolACE
        conv = [c for c in row["conversations"] if isinstance(c, dict)]
        role = lambda c: str(c.get("from") or c.get("role") or "").lower()  # noqa: E731
        text = lambda c: str(c.get("value") if c.get("value") is not None else c.get("content") or "")  # noqa: E731
        tools = _loads(row.get("tools"))
        if not tools:
            sys_txt = row.get("system") or next((text(c) for c in conv if role(c) == "system"), "")
            tools = _tools_from_text(sys_txt) or _loads(sys_txt)
        u = next((c for c in conv if role(c) in ("human", "user")), None)
        if u is not None:
            user = text(u)
            nxt = conv[conv.index(u) + 1] if conv.index(u) + 1 < len(conv) else None
            if nxt is not None and role(nxt) in ("gpt", "assistant", "function_call"):
                v = text(nxt)
                m = TOOL_CALL_RX.search(v)
                call = _call(m.group(1)) if m else (_call(v) if v.strip().startswith("{") else _py_call(v))
    elif "system" in row and "chat" in row:                                         # Glaive v2
        tools = _tools_from_text(str(row["system"]))
        chat = str(row["chat"])
        m = re.match(r"\s*USER:\s*(.*?)\s*\n+\s*ASSISTANT:\s*(.*?)(?:<\|endoftext\|>|\n\n\n|$)", chat, re.S)
        if m:
            user, ans = m.group(1), m.group(2)
            if "<functioncall>" in ans:
                s = ans.split("<functioncall>", 1)[1]
                n = re.search(r'"name"\s*:\s*"([^"]+)"', s)
                a = re.search(r"\"arguments\"\s*:\s*'(.*)'\s*\}", s, re.S)
                args = _loads(a.group(1)) if a else {}
                call = {"name": n.group(1), "arguments": args if isinstance(args, dict) else {}} if n else None
    if not isinstance(tools, list) or not isinstance(user, str) or call is None:
        return None
    nt = [x for x in (norm_tool(t) for t in tools) if x]
    if len(nt) != len(tools):
        return None
    return {"tools": nt, "user": user, "call": call}


# ------------------------------------------------------------------ cleaning, duplicates, contamination
def norm_text(s: str) -> str:
    s = re.sub(r"\s+", " ", str(s or "")).strip().lower()
    return s.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))


def shingles(s: str, k: int = 5) -> set:
    t = norm_text(s)
    if len(t) <= k:
        return {zlib.crc32(t.encode())} if t else set()
    return {zlib.crc32(t[i:i + k].encode()) for i in range(len(t) - k + 1)}


def jaccard(a: set, b: set) -> float:
    return len(a & b) / max(1, len(a | b))


def quality(ex: dict) -> str:
    """'' when the example is good enough to train on, otherwise why not."""
    u = ex["user"].strip()
    if not 3 <= len(u) <= 1500:
        return "request too short or too long"
    if not 1 <= len(ex["tools"]) <= 10:
        return "too many or no tools"
    names = [t["function"]["name"] for t in ex["tools"]]
    if len(set(names)) != len(names):
        return "duplicate tool names"
    if ex["call"]["name"] not in names:
        return "the answer calls a tool that was not offered"
    try:
        if len(json.dumps(ex["call"]["arguments"], ensure_ascii=False)) > 1500 or len(json.dumps(ex["tools"], ensure_ascii=False)) > 5000:
            return "arguments or tool list too long"
    except (TypeError, ValueError):
        return "arguments are not JSON"
    if sum(ch.isprintable() or ch in "\n\t" for ch in u) < 0.95 * len(u):
        return "unreadable text"
    return ""


def exact_key(ex: dict) -> str:
    names = sorted(t["function"]["name"] for t in ex["tools"])
    return hashlib.sha256(json.dumps([norm_text(ex["user"]), names, ex["call"]["name"]], ensure_ascii=False).encode()).hexdigest()


def near_duplicates(texts: list[str], threshold: float = 0.85, perms: int = 32, bands: int = 8) -> set:
    """Indexes of texts that are near-duplicates of an earlier one (MinHash + LSH, verified by exact Jaccard)."""
    import random
    rnd = random.Random(1234)
    prime = (1 << 61) - 1
    coefs = [(rnd.randrange(1, prime) | 1, rnd.randrange(0, prime)) for _ in range(perms)]
    rows_per = perms // bands
    sets = [shingles(t) for t in texts]
    buckets: dict = {}
    drop = set()
    for i, s in enumerate(sets):
        if not s:
            continue
        sig = [min((a * x + b) % prime for x in s) for a, b in coefs]
        cands = set()
        for bnd in range(bands):
            key = (bnd, tuple(sig[bnd * rows_per:(bnd + 1) * rows_per]))
            cands.update(buckets.get(key, ()))
            buckets.setdefault(key, []).append(i)
        if any(j not in drop and jaccard(s, sets[j]) >= threshold for j in cands):
            drop.add(i)
    return drop


def frozen_items(suites_dir: Path) -> list[dict]:
    """Every frozen evaluation item (all suites, both splits): training data must never contain them."""
    out = []
    for f in sorted(Path(suites_dir).glob("*.jsonl")):
        for line in f.read_text(encoding="utf-8").splitlines():
            if line.strip():
                it = json.loads(line)
                out.append({"suite": f.stem, "id": it.get("id"), "text": str(it.get("input", ""))})
    return out


class Contamination:
    """Finds training rows that copy or nearly copy a frozen test item (exact text, containment or high overlap)."""

    def __init__(self, items: list[dict]):
        self.items = items
        self.sets = [shingles(i["text"]) for i in items]
        self.norm = [norm_text(i["text"]) for i in items]
        self.index: dict = {}
        for n, s in enumerate(self.sets):
            for x in s:
                self.index.setdefault(x, []).append(n)

    def hit(self, text: str) -> str:
        t = norm_text(text)
        s = shingles(text)
        counts: dict = {}
        for x in s:
            for n in self.index.get(x, ()):
                counts[n] = counts.get(n, 0) + 1
        for n, c in counts.items():
            item = self.sets[n]
            if self.norm[n] and (self.norm[n] in t or t in self.norm[n] and len(t) > 20):
                return self.items[n]["suite"] + "/" + str(self.items[n]["id"])
            if c / max(1, len(item)) >= 0.7 or c / max(1, len(item | s)) >= 0.5:
                return self.items[n]["suite"] + "/" + str(self.items[n]["id"])
        return ""


# ------------------------------------------------------------------ the whole build
def conversation_opt_in(settings) -> bool:
    try:
        return bool(settings.get(OPT_IN_SETTING, False))
    except Exception:  # noqa: BLE001
        return False


def format_row(ex: dict) -> dict:
    """The row the trainer and the evaluator read: tools + messages for the prompt, and the expected first call."""
    return {"id": ex["key"][:16], "source": ex["source"], "tools": ex["tools"],
            "messages": [{"role": "system", "content": TOOL_SYSTEM}, {"role": "user", "content": ex["user"].strip()}],
            "call": ex["call"]}


def build(sources: list[dict], out_dir: Path, suites_dir: Path, sizes=(600, 60, 60), settings=None) -> dict:
    """sources: [{'kind': 'ready-made'|'generated'|'verified'|'traces'|'conversations', 'id', 'revision', 'license',
    'license_decision', 'examples': [{'tools','user','call'} or raw rows], 'raw': bool}]. Writes train/validation/test
    .jsonl and manifest.json into out_dir; returns the manifest."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    c = {"read": 0, "unreadable": 0, "quality_out": {}, "exact_duplicates": 0, "near_duplicates": 0, "contaminated": 0,
         "contaminated_items": {}, "sensitive_removed": {}}
    src_records, pool = [], []
    for s in sources:
        kind = s.get("kind", "ready-made")
        rec = {k: s.get(k) for k in ("kind", "id", "revision", "license", "license_decision", "file", "url")}
        if kind == "conversations" and not conversation_opt_in(settings):
            rec["used"] = False
            rec["reason"] = f"private conversations are used only after the user switches on {OPT_IN_SETTING} (off)"
            src_records.append(rec)
            continue
        if kind == "ready-made" and s.get("license_decision") != "accepted":
            rec["used"] = False
            rec["reason"] = "license not accepted"
            src_records.append(rec)
            continue
        n_in = 0
        for row in s.get("examples") or []:
            if kind == "traces" and not (isinstance(row, dict) and row.get("approved") is True):
                continue
            if kind == "verified" and not (isinstance(row, dict) and row.get("verified", True) is True):
                continue
            ex = to_example(row) if s.get("raw", True) else row
            c["read"] += 1
            n_in += 1
            if ex is None:
                c["unreadable"] += 1
                continue
            ex["source"] = s.get("id") or kind
            pool.append(ex)
        rec["rows_read"] = n_in
        rec["used"] = True
        src_records.append(rec)
    kept = []
    for ex in pool:                                   # cleaning + quality
        ex["user"] = re.sub(r"[ \t]+", " ", ex["user"]).strip()
        why = quality(ex)
        if why:
            c["quality_out"][why] = c["quality_out"].get(why, 0) + 1
            continue
        kept.append(ex)
    seen, uniq = set(), []                            # exact duplicates
    for ex in kept:
        ex["key"] = exact_key(ex)
        if ex["key"] in seen:
            c["exact_duplicates"] += 1
            continue
        seen.add(ex["key"])
        uniq.append(ex)
    uniq.sort(key=lambda e: e["key"])                 # fixed order: the same data gives the same result
    drop = near_duplicates([e["user"] for e in uniq])
    c["near_duplicates"] = len(drop)
    uniq = [e for i, e in enumerate(uniq) if i not in drop]
    cont = Contamination(frozen_items(suites_dir))     # contamination against every frozen evaluation item
    clean = []
    for ex in uniq:
        hit = cont.hit(ex["user"])
        if hit:
            c["contaminated"] += 1
            c["contaminated_items"][hit] = c["contaminated_items"].get(hit, 0) + 1
            continue
        found = scan_sensitive(json.dumps([ex["user"], ex["tools"], ex["call"]], ensure_ascii=False))
        if found:
            for k in found:
                c["sensitive_removed"][k] = c["sensitive_removed"].get(k, 0) + 1
            continue
        clean.append(ex)
    splits = {"train": [], "validation": [], "test": []}
    for ex in clean:                                  # fixed split from the row's own hash
        b = int(ex["key"][:8], 16) % 1000
        splits["train" if b < 800 else "validation" if b < 900 else "test"].append(ex)
    caps = dict(zip(("train", "validation", "test"), sizes))
    man_splits, blocked = {}, []
    for name, rows in splits.items():
        rows = rows[:caps[name]] if caps[name] else rows
        lines = [json.dumps(format_row(e), ensure_ascii=False) for e in rows]
        for ln in lines:                              # the final scan: anything left blocks training
            f = scan_sensitive(ln)
            if f:
                blocked.append(f"{name}: {', '.join(f)}")
        data = ("\n".join(lines) + "\n").encode("utf-8") if lines else b""
        (out_dir / f"{name}.jsonl").write_bytes(data)
        man_splits[name] = {"rows": len(lines), "sha256": hashlib.sha256(data).hexdigest(), "file": f"{name}.jsonl",
                            "tools_called": len({json.loads(x)["call"]["name"] for x in lines})}
    version = "dsv-" + hashlib.sha256("".join(man_splits[k]["sha256"] for k in man_splits).encode()).hexdigest()[:12]
    man = {"version": version, "created": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()), "task": "tool choice",
           "format": "tools + messages -> first tool call", "system_prompt": TOOL_SYSTEM, "sources": src_records,
           "counts": c, "splits": man_splits, "blocked": bool(blocked), "block_reasons": blocked[:20],
           "private_conversations": "used (opted in)" if conversation_opt_in(settings) else "not used (no opt-in)",
           "frozen_suites_checked": sorted({i["suite"] for i in cont.items}), "frozen_items_checked": len(cont.items)}
    (out_dir / "manifest.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
    return man
