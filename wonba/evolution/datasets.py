"""Search ready-made open datasets for a weakness the lab measured (System 3.3, dataset search step).

The Hugging Face datasets API is asked for datasets that match the weakness (tool choice, Arabic instructions, code,
reasoning). Every candidate is recorded with its id, revision (commit sha), license, size, downloads and whether it is
gated, and gets a license decision:
  accepted        permissive (Apache-2.0, MIT, BSD, CC-BY, CC-BY-SA, CC0, ODC-BY, PDDL, CDLA-Permissive, Unlicense)
  non-commercial  CC-BY-NC and the like: marked clearly and never used for WONBA's product model
  refused         unknown, missing, "other", copyleft software licenses, model-specific licenses
Gated, private or disabled datasets are refused too (they cannot be downloaded without an account's agreement).

The search needs huggingface.co, so it runs in CI (the model-pipeline workflow); `fetch_json` can be replaced in tests.
Standard library only.
"""
from __future__ import annotations

import json
import re
import time
import urllib.parse
import urllib.request
from pathlib import Path

HF = "https://huggingface.co"
UA = {"User-Agent": "wonba-dataset-search/1.0"}

PERMISSIVE = {"apache-2.0", "mit", "bsd", "bsd-2-clause", "bsd-3-clause", "cc-by-2.0", "cc-by-2.5", "cc-by-3.0", "cc-by-4.0",
              "cc-by-sa-3.0", "cc-by-sa-4.0", "cc0-1.0", "odc-by", "pddl", "cdla-permissive-1.0", "cdla-permissive-2.0",
              "unlicense", "odbl"}
NON_COMMERCIAL = re.compile(r"(^|-)nc(-|$)|non-?commercial", re.I)

# weakness (a lab suite) -> searches; screen steps have no ready-made equivalent (WONBA generates them)
QUERIES = {"tools": ["function calling", "tool calling", "function-calling", "tool use"],
           "coding": ["python code instructions", "code instructions", "code alpaca"],
           "reasoning": ["math word problems", "grade school math", "gsm8k"],
           "arabic": ["arabic instructions", "arabic instruct", "arabic sft"],
           "planning": ["task planning instructions"]}


def license_decision(lic: str | None) -> dict:
    """{'license', 'decision': accepted | non-commercial | refused, 'reason'} for a license id from the dataset card."""
    raw = (lic or "").strip()
    v = raw.lower()
    if not v or v in ("unknown", "other", "none", "n/a"):
        return {"license": raw or "missing", "decision": "refused", "reason": "the license is unknown or missing"}
    if NON_COMMERCIAL.search(v):
        return {"license": raw, "decision": "non-commercial",
                "reason": "non-commercial license: marked and not used for the product model"}
    if v in PERMISSIVE:
        return {"license": raw, "decision": "accepted", "reason": "permissive license"}
    return {"license": raw, "decision": "refused", "reason": f"'{raw}' is not on the accepted list"}


def _license_of(info: dict) -> str:
    card = info.get("cardData") or {}
    lic = card.get("license")
    if isinstance(lic, list):
        lic = lic[0] if len(lic) == 1 else ",".join(map(str, lic))
    if lic:
        return str(lic)
    for t in info.get("tags") or []:
        if isinstance(t, str) and t.startswith("license:"):
            return t.split(":", 1)[1]
    return ""


def fetch_json(url: str, timeout: float = 30):
    req = urllib.request.Request(url, headers=UA)
    with urllib.request.urlopen(req, timeout=timeout) as r:      # noqa: S310 (https only, fixed host)
        return json.loads(r.read().decode("utf-8"))


def _size(info: dict) -> dict:
    files = [s for s in info.get("siblings") or [] if isinstance(s, dict)]
    data = [s for s in files if re.search(r"\.(jsonl?|parquet|csv)$", s.get("rfilename", ""), re.I)]
    out = {"files": len(files), "data_files": [{"name": s["rfilename"], "bytes": s.get("size")} for s in data[:40]]}
    sizes = [s.get("size") for s in files if isinstance(s.get("size"), int)]
    if sizes:
        out["bytes"] = sum(sizes)
    di = (info.get("cardData") or {}).get("dataset_info")
    for d in di if isinstance(di, list) else [di] if isinstance(di, dict) else []:
        if isinstance(d, dict) and d.get("dataset_size"):
            out["dataset_size"] = d.get("dataset_size")
            out["examples"] = sum(int(s.get("num_examples") or 0) for s in d.get("splits") or [] if isinstance(s, dict))
            break
    return out


def describe(dataset_id: str, fetch=fetch_json) -> dict:
    """One dataset with its revision, license decision and size (from the dataset's own API page)."""
    info = fetch(f"{HF}/api/datasets/{urllib.parse.quote(dataset_id, safe='/')}?blobs=true")
    lic = license_decision(_license_of(info))
    gated = info.get("gated")
    rec = {"id": info.get("id") or dataset_id, "revision": info.get("sha", ""), "last_modified": info.get("lastModified", ""),
           "downloads": info.get("downloads"), "likes": info.get("likes"), "gated": bool(gated) and gated is not False,
           "private": bool(info.get("private")), "disabled": bool(info.get("disabled")), **lic, "size": _size(info),
           "url": f"{HF}/datasets/{info.get('id') or dataset_id}"}
    if rec["decision"] == "accepted" and (rec["gated"] or rec["private"] or rec["disabled"]):
        rec["decision"] = "refused"
        rec["reason"] = "gated, private or disabled: cannot be downloaded without an account's agreement"
    if rec["decision"] == "accepted" and not rec["revision"]:
        rec["decision"] = "refused"
        rec["reason"] = "no revision to pin"
    return rec


def mark_gated_copies(cands: list[dict]) -> None:
    """A re-upload of a gated dataset under another account is refused too: its publisher asks for an agreement
    before use, and a copy must not be a way around that."""
    gated = [c["id"] for c in cands if c.get("gated")]
    for c in cands:
        if c["decision"] != "accepted":
            continue
        name = c["id"].split("/")[-1].lower()
        orig = next((g for g in gated if g != c["id"] and g.split("/")[-1].lower() in name), "")
        if orig:
            c["decision"] = "refused"
            c["reason"] = f"a copy of the gated dataset {orig}: its publisher asks for an agreement before use"


def search(weakness: str, limit: int = 12, fetch=fetch_json, pause: float = 0.3) -> dict:
    """Candidates for a weakness, most downloaded first, each with its license decision. Never downloads data."""
    queries = QUERIES.get(weakness)
    if not queries:
        return {"weakness": weakness, "queries": [], "candidates": [], "note": "no ready-made data is searched for this weakness"}
    seen, ids = set(), []
    for q in queries:
        url = f"{HF}/api/datasets?" + urllib.parse.urlencode({"search": q, "sort": "downloads", "direction": "-1", "limit": str(limit)})
        try:
            for d in fetch(url):
                i = d.get("id")
                if i and i not in seen:
                    seen.add(i)
                    ids.append((d.get("downloads") or 0, i))
        except Exception as e:  # noqa: BLE001
            ids.append((-1, f"!error {q}: {type(e).__name__}: {str(e)[:120]}"))
        time.sleep(pause)
    ids.sort(key=lambda x: -x[0])
    cands, errors = [], []
    for _, i in ids[: limit * 2]:
        if i.startswith("!error"):
            errors.append(i[1:])
            continue
        try:
            cands.append(describe(i, fetch))
        except Exception as e:  # noqa: BLE001
            errors.append(f"{i}: {type(e).__name__}: {str(e)[:120]}")
        time.sleep(pause)
    mark_gated_copies(cands)
    counts = {k: sum(1 for c in cands if c["decision"] == k) for k in ("accepted", "non-commercial", "refused")}
    return {"weakness": weakness, "queries": queries, "searched_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
            "candidates": cands, "counts": counts, "errors": errors}


def download(rec: dict, file: str, dest: Path, max_bytes: int = 700 * 1024 * 1024) -> Path:
    """One data file of an accepted dataset at its pinned revision (resolve/<sha>/<file>)."""
    if rec.get("decision") != "accepted":
        raise PermissionError(f"{rec.get('id')}: {rec.get('reason')}")
    url = f"{HF}/datasets/{rec['id']}/resolve/{rec['revision']}/{urllib.parse.quote(file)}"
    dest.parent.mkdir(parents=True, exist_ok=True)
    got = 0
    with urllib.request.urlopen(urllib.request.Request(url, headers=UA), timeout=120) as r, open(dest, "wb") as f:  # noqa: S310
        while True:
            chunk = r.read(1 << 20)
            if not chunk:
                break
            got += len(chunk)
            if got > max_bytes:
                raise ValueError(f"{file} is bigger than {max_bytes // (1024 * 1024)} MB")
            f.write(chunk)
    return dest
