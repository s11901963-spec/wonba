"""Model registry (System 3.4 to 3.6): every base model and every trained version, append-only.

A base model is recorded by its Hugging Face id AND revision (commit sha), so the original weights are always the
exact ones that were evaluated; WONBA never writes over them. A trained version (a LoRA adapter, or new weights from
full fine-tuning) is recorded with: base, version number, dataset version and manifest hash, training configuration,
checkpoint location (a CI artifact or a local folder) with the sha256 of every file, the baseline and candidate
evaluations on the same items, the decision, its status, the previous version and whether rollback is possible.

Statuses: failed (training or evaluation did not finish), rejected (regression or no measurable improvement),
awaiting-approval (passed every check; nothing is deployed before the owner approves), approved, active, retired,
unusable (its checkpoint failed the sha256 re-check). Versions are never deleted.
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import time
from pathlib import Path

KINDS = {"weights": "WEIGHT TRAINING", "adapter": "ADAPTER TRAINING"}
TOLERANCE = 5.0          # points: a guard suite may drop this much before it counts (with at least two net losses)


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())


def sha256_file(p: Path) -> str:
    h = hashlib.sha256()
    with open(p, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def hash_dir(d: Path) -> dict:
    """{relative path: sha256} of every file in a checkpoint folder."""
    d = Path(d)
    return {str(p.relative_to(d)).replace(os.sep, "/"): sha256_file(p) for p in sorted(d.rglob("*")) if p.is_file()}


def sign_test(wins: int, losses: int) -> float:
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    return min(1.0, 2 * sum(math.comb(n, i) for i in range(k + 1)) / 2 ** n)


def regressed(delta: float, wins: int, losses: int, tol: float = TOLERANCE) -> bool:
    """The lab's rule: a drop beyond the tolerance AND at least two more items worse than better."""
    return delta < -tol and losses - wins >= 2


def paired(base: list[dict], cand: list[dict]) -> dict:
    """Item-by-item comparison of two runs over the same item ids."""
    b = {r["id"]: float(r["score"]) for r in base}
    c = {r["id"]: float(r["score"]) for r in cand}
    ids = [i for i in b if i in c]
    wins = sum(1 for i in ids if c[i] > b[i])
    losses = sum(1 for i in ids if c[i] < b[i])
    sa = 100 * sum(b[i] for i in ids) / max(1, len(ids))
    sb = 100 * sum(c[i] for i in ids) / max(1, len(ids))
    return {"n": len(ids), "baseline": round(sa, 1), "candidate": round(sb, 1), "delta": round(sb - sa, 1),
            "wins": wins, "losses": losses, "p": round(sign_test(wins, losses), 4)}


def decide(base_eval: dict, cand_eval: dict, target: list[str], guards: list[str], alpha: float = 0.05) -> dict:
    """Promotion rule: the target ability improves measurably (paired sign test p < alpha over all target items, and
    a positive difference) and no target or guard suite regresses. Otherwise the candidate is rejected."""
    out = {"suites": {}, "target": target, "guards": guards, "alpha": alpha, "tolerance": TOLERANCE}
    for s in sorted(set(base_eval.get("suites", {})) & set(cand_eval.get("suites", {}))):
        out["suites"][s] = paired(base_eval["suites"][s]["items"], cand_eval["suites"][s]["items"])
    t_items_b = [dict(r, id=f"{s}/{r['id']}") for s in target if s in base_eval.get("suites", {}) for r in base_eval["suites"][s]["items"]]
    t_items_c = [dict(r, id=f"{s}/{r['id']}") for s in target if s in cand_eval.get("suites", {}) for r in cand_eval["suites"][s]["items"]]
    out["target_combined"] = tc = paired(t_items_b, t_items_c)
    reasons, ok = [], True
    missing = [s for s in target + guards if s not in out["suites"]]
    if missing:
        ok = False
        reasons.append("not evaluated on both sides: " + ", ".join(missing))
    for s in target + guards:
        r = out["suites"].get(s)
        if r and regressed(r["delta"], r["wins"], r["losses"]):
            ok = False
            reasons.append(f"regression on {s}: {r['baseline']} -> {r['candidate']} ({r['wins']} better, {r['losses']} worse)")
    if not (tc["delta"] > 0 and tc["p"] < alpha):
        ok = False
        reasons.append(f"no measurable improvement on {', '.join(target)}: {tc['baseline']} -> {tc['candidate']}, "
                       f"{tc['wins']} better and {tc['losses']} worse, sign test p = {tc['p']}")
    if ok:
        reasons.append(f"improved on {', '.join(target)}: {tc['baseline']} -> {tc['candidate']} (p = {tc['p']}), no regression")
    out["passed"] = ok
    out["status"] = "awaiting-approval" if ok else "rejected"
    out["reasons"] = reasons
    return out


class ModelRegistry:
    """A JSON file with bases, versions and an event history. Writes go to a temp file and are renamed into place."""

    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)
        if self.path.exists():
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.data = {"schema": 1, "bases": {}, "versions": [], "active": {}, "history": []}

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.data, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self.path)

    def _event(self, what: str, **kw):
        self.data["history"].append({"t": _now(), "event": what, **kw})

    # ---------------------------------------------------------------- bases (original checkpoints)
    def add_base(self, model: str, revision: str, **facts) -> dict:
        bid = f"{model}@{revision[:12]}" if revision else model
        if bid not in self.data["bases"]:
            self.data["bases"][bid] = {"id": bid, "model": model, "revision": revision, "checkpoint": f"hf://{model}@{revision}",
                                       "original": True, "modified_by_wonba": False, "added": _now(), **facts}
            self._event("base", id=bid)
        return self.data["bases"][bid]

    # ---------------------------------------------------------------- trained versions
    def versions(self, base: str | None = None) -> list:
        return [v for v in self.data["versions"] if base is None or v.get("base") == base]

    def get(self, vid: str) -> dict:
        for v in self.data["versions"]:
            if v["id"] == vid:
                return v
        raise KeyError(f"unknown model version {vid}")

    def add_version(self, base: str, kind: str, task: str, **rec) -> dict:
        if base not in self.data["bases"]:
            raise KeyError(f"register the base model first: {base}")
        if kind not in KINDS:
            raise ValueError(f"kind must be one of {', '.join(KINDS)}")
        n = 1 + sum(1 for v in self.data["versions"] if v["base"] == base and v.get("task") == task)
        slug = self.data["bases"][base]["model"].split("/")[-1].lower()
        vid = f"{slug}-{task.replace(' ', '-')}-v{n}"
        prev = self.data["active"].get(f"{base}|{task}") or ""
        v = {"id": vid, "base": base, "kind": kind, "kind_label": KINDS[kind], "task": task, "version": n, "created": _now(),
             "previous": prev, "status": rec.pop("status", "candidate"), "rollback": {"available": bool(prev), "to": prev}, **rec}
        self.data["versions"].append(v)
        self._event("version", id=vid, status=v["status"])
        return v

    def set_status(self, vid: str, status: str, why: str = "", by: str = ""):
        v = self.get(vid)
        v["status"] = status
        v.setdefault("status_log", []).append({"t": _now(), "status": status, "why": why, "by": by})
        self._event("status", id=vid, status=status, why=why, by=by)

    def approve(self, vid: str, by: str) -> dict:
        """The owner's approval: only a version that passed every check can be approved; it then becomes active for its
        base and task, and the version it replaces stays available for rollback."""
        v = self.get(vid)
        if v["status"] != "awaiting-approval":
            raise PermissionError(f"{vid} is {v['status']}: only a version that passed evaluation can be approved")
        if not by:
            raise PermissionError("approval needs the owner")
        key = f"{v['base']}|{v['task']}"
        prev = self.data["active"].get(key, "")
        if prev:
            self.set_status(prev, "retired", f"replaced by {vid}", by)
        self.data["active"][key] = vid
        v["previous"] = prev
        v["rollback"] = {"available": bool(prev), "to": prev or "the original base model"}
        self.set_status(vid, "active", "approved by the owner", by)
        return v

    def rollback(self, vid: str, by: str) -> dict:
        """Back to the version before `vid` (or to the untouched base model when there was none)."""
        v = self.get(vid)
        key = f"{v['base']}|{v['task']}"
        if self.data["active"].get(key) != vid:
            raise ValueError(f"{vid} is not the active version")
        prev = v.get("previous") or ""
        if prev:
            self.data["active"][key] = prev
            self.set_status(prev, "active", f"rollback from {vid}", by)
        else:
            self.data["active"].pop(key, None)
        self.set_status(vid, "rolled-back", f"rollback to {prev or 'the original base model'}", by)
        return {"active": prev or v["base"], "rolled_back": vid}

    def verify(self, vid: str, folder: str | os.PathLike) -> dict:
        """Re-hash a checkpoint and compare with the hashes recorded when it was registered."""
        v = self.get(vid)
        want = (v.get("checkpoint") or {}).get("files") or {}
        got = hash_dir(Path(folder))
        bad = sorted(k for k in want if got.get(k) != want[k])
        missing = sorted(k for k in want if k not in got)
        ok = bool(want) and not bad and not missing
        res = {"version": vid, "ok": ok, "checked": len(want), "mismatched": [k for k in bad if k not in missing],
               "missing": missing, "t": _now()}
        v.setdefault("integrity", []).append(res)
        if not ok and v["status"] not in ("rejected", "failed"):
            self.set_status(vid, "unusable", "checkpoint failed the sha256 re-check", "monitor")
        return res
