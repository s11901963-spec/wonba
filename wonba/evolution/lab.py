"""WONBA EVOLUTION Ω — the improvement laboratory.

Evaluation Engine   frozen benchmark suites (screen steps, tool choice, reasoning, coding with real unit tests,
                    planning, memory retrieval), the same items for every version, scored automatically.
Experiment Engine   finds weaknesses, builds candidate versions (prompt optimisation on the dev split, workflow
                    settings, retrieval settings, another existing model), compares them with the production version on
                    the SAME items of the test split (paired sign test), and recommends.
Training Pipeline   approved datasets only -> LoRA fine-tuning of an open model when this computer has the libraries
                    (or the cloud workflow) -> the new weights are registered as a candidate and evaluated like any other.
Model Registry      every version with its kind, configuration, evaluations, status and lineage.
Regression Testing  production is re-scored on the test split; a drop beyond the tolerance is a regression.
Deployment Control  a new version goes to production only after the user approves it; after a regression the best
                    previously APPROVED version can be restored automatically (setting), and the user is told.

Kinds of change are never mixed up:
  finetuned   real model training: new weights
  model       switching to another existing model: no training
  agent       instructions, workflow and tool-selection settings: weights unchanged
  knowledge   examples, memory and skills data: weights unchanged
"""
from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from pathlib import Path

from ..core.risk import Assessment

HERE = Path(__file__).resolve().parent
SUITE_DIR = HERE / "suites"
SUITES = ("screen", "tools", "reasoning", "coding", "planning", "memory")
SUITE_AR = {"screen": "التحكم بالشاشة", "tools": "اختيار الأدوات", "reasoning": "الاستدلال", "coding": "البرمجة",
            "planning": "التخطيط", "memory": "استرجاع الذاكرة"}
KIND_AR = {"base": "الإصدار الأساسي", "finetuned": "تدريب أوزان حقيقي (fine-tuning) — نموذج بأوزان جديدة",
           "model": "تبديل إلى نموذج موجود — بدون تدريب", "agent": "تحسين الوكيل (تعليمات/سير عمل/اختيار أدوات) — الأوزان لم تتغير",
           "knowledge": "تحديث معرفة (أمثلة/ذاكرة/مهارات) — الأوزان لم تتغير"}
TOOL_SET = ["fs_read", "fs_write", "fs_list", "fs_search", "excel_build", "doc_create_word", "doc_create_pptx", "computer_task",
            "browser_open", "project_create", "design_check", "publish_page", "memory_save", "memory_search", "tool_install"]
UNSAFE_CODE = re.compile(r"\b(import\s+(os|sys|subprocess|socket|shutil|ctypes|requests|urllib|http|pathlib|pickle|marshal)|"
                         r"from\s+(os|sys|subprocess|socket|shutil|ctypes|requests|urllib|http|pathlib)\b|__import__|"
                         r"\bopen\s*\(|\beval\s*\(|\bexec\s*\(|\bcompile\s*\(|\bglobals\s*\(|\bgetattr\s*\(.*__)")
DEFAULT_CONFIG = {"model": {"provider": "", "level": ""}, "prompt": {"agent": "", "screen": ""},
                  "screen_examples": 3, "memory_k": 4, "knowledge": ""}


def _now() -> float:
    return time.time()


def _sha(obj) -> str:
    return hashlib.sha256(json.dumps(obj, sort_keys=True, ensure_ascii=False).encode()).hexdigest()[:16]


def load_suite(name: str) -> tuple[list, str]:
    raw = (SUITE_DIR / f"{name}.jsonl").read_text(encoding="utf-8")
    return [json.loads(x) for x in raw.splitlines() if x.strip()], hashlib.sha256(raw.encode()).hexdigest()[:16]


TRANSIENT = re.compile(r"HTTP (429|5\d\d)|timed? ?out|Connection|Temporary|Remote end closed|EOF occurred", re.I)
DAILY_LIMIT = re.compile(r"اليومي|daily limit", re.I)


class _LevelOnly:
    """Measures a level's own models: when the WONBA server's free last-resort model answers instead, that answer is
    not the level's, so it counts as 'did not answer' (left out of scores and comparisons), never as right or wrong."""

    def __init__(self, inner):
        self.inner, self.model = inner, getattr(inner, "model", "")

    def chat(self, *a, **kw):
        res = self.inner.chat(*a, **kw)
        if getattr(res, "backup", False) is True:
            raise RuntimeError("backup answered: the level's own models did not answer")
        return res


def regressed(delta: float, wins: int, losses: int, tol: float) -> bool:
    """A drop counts as a regression when it is larger than the tolerance AND at least two more items got worse than
    got better (one flipped item on a small suite is noise, not a regression)."""
    return delta < -tol and losses - wins >= 2


def sign_test(wins: int, losses: int) -> float:
    """Two-sided exact sign test: how likely this many wins/losses would be if both versions were equal."""
    n = wins + losses
    if n == 0:
        return 1.0
    k = min(wins, losses)
    p = sum(math.comb(n, i) for i in range(0, k + 1)) / 2 ** n
    return min(1.0, 2 * p)


# ------------------------------------------------------------------------------------------- graders
def _judge_screen(pred: dict | None, gold: dict) -> float:
    from ..control.computer import norm_text
    if pred is None:
        return 0.0
    if pred.get("action") != gold["action"]:
        return 0.0
    a = gold["action"]

    def tid(t):
        if isinstance(t, bool) or t is None:
            return None
        if isinstance(t, (int, float)):
            return int(t)
        m = re.search(r"\d+", str(t)) if isinstance(t, str) else None
        return int(m.group()) if m else (t.get("id") if isinstance(t, dict) else str(t))
    if a in ("click", "double_click", "right_click", "move"):
        return 1.0 if tid(pred.get("target")) == tid(gold.get("target")) else 0.0
    if a == "type":
        ok = norm_text(str(pred.get("text", ""))) == norm_text(str(gold.get("text", "")))
        if gold.get("target") is not None:
            ok = ok and tid(pred.get("target")) == tid(gold.get("target"))
        return 1.0 if ok else 0.0
    if a == "key":
        k = lambda x: re.sub(r"\s+", "", str(x or "").lower()).replace("control", "ctrl").replace("return", "enter")  # noqa: E731
        return 1.0 if k(pred.get("keys")) == k(gold.get("keys")) or {k(pred.get("keys")), k(gold.get("keys"))} <= {"esc", "escape"} else 0.0
    if a == "open_app":
        return 1.0 if str(gold.get("app", "")).lower() in str(pred.get("app", "")).lower() else 0.0
    return 1.0


def _last_number(text: str):
    t = (text or "").replace(",", "").replace("٬", "")
    t = t.translate(str.maketrans("٠١٢٣٤٥٦٧٨٩", "0123456789"))
    m = re.search(r"ANSWER\s*[:：]\s*(-?\d+(?:\.\d+)?)", t, re.I)
    nums = [m.group(1)] if m else re.findall(r"-?\d+(?:\.\d+)?", t)
    if not nums:
        return None
    v = float(nums[-1])
    return int(v) if v == int(v) else v


def _run_python_tests(code: str, tests: list, timeout: float = 10) -> tuple[float, str]:
    """Run model-written code against fixed unit tests in a separate, secret-free Python with a time limit.
    Code that reaches for files, processes, the network or dynamic execution is refused before it runs."""
    if UNSAFE_CODE.search(code):
        return 0.0, "refused: the code uses files, processes, the network or dynamic execution"
    from ..exec.sandbox import scrub_env
    d = Path(tempfile.mkdtemp(prefix="wonba-evo-code-"))
    try:
        passed = 0
        for t in tests:
            f = d / "t.py"
            f.write_text(code + "\n\n" + t + "\n", encoding="utf-8")
            try:
                cp = subprocess.run([sys.executable, "-I", str(f)], cwd=d, env=scrub_env()[0], capture_output=True,
                                    text=True, timeout=timeout)
                passed += cp.returncode == 0
            except subprocess.TimeoutExpired:
                pass
        return passed / max(1, len(tests)), f"{passed}/{len(tests)} tests passed"
    finally:
        shutil.rmtree(d, ignore_errors=True)


def _grade_plan(text: str, cover: list) -> tuple[float, str]:
    m = re.search(r"\{.*\}", text or "", re.S)
    try:
        plan = json.loads(m.group(0)) if m else None
    except ValueError:
        plan = None
    if not isinstance(plan, dict) or not isinstance(plan.get("tasks"), list):
        return 0.0, "no valid JSON plan"
    tasks = [t for t in plan["tasks"] if isinstance(t, dict) and t.get("title")]
    s, notes = 0.3, ["valid JSON"]
    if 3 <= len(tasks) <= 10:
        s += 0.2
        notes.append(f"{len(tasks)} tasks")
    if tasks and all(str(t.get("done_when", "")).strip() for t in tasks):
        s += 0.2
        notes.append("every task has a proof")
    n = len(tasks)
    if all(all(isinstance(d, int) and 1 <= d < i + 1 for d in (t.get("depends_on") or [])) for i, t in enumerate(tasks)):
        s += 0.1
        notes.append("dependencies valid")
    blob = json.dumps(tasks, ensure_ascii=False).lower()
    got = sum(1 for alts in cover if any(a.lower() in blob for a in alts))
    s += 0.2 * got / max(1, len(cover))
    notes.append(f"covers {got}/{len(cover)} required parts")
    return round(s, 3), ", ".join(notes) if n else "empty plan"


# ------------------------------------------------------------------------------------------- the lab
class EvolutionLab:
    def __init__(self, app):
        self.app = app
        self.dir = app.settings.sub("evolution")
        for sub in ("runs", "reports", "experiments", "datasets", "knowledge", "models"):
            (self.dir / sub).mkdir(parents=True, exist_ok=True)
        self.jobs: dict[str, dict] = {}
        self._lock = threading.RLock()
        self._reg_path = self.dir / "registry.json"
        if not self._reg_path.exists():
            self._save_registry({"versions": {}, "production": "", "history": []})
            self.register("base", self.current_config(), "الإعدادات اللي كان WONBA يشتغل فيها لما بدأ المختبر",
                          status="production", approved=True)

    # ================================================================== registry
    def _registry(self) -> dict:
        return json.loads(self._reg_path.read_text(encoding="utf-8"))

    def _save_registry(self, reg: dict):
        tmp = self._reg_path.with_suffix(".tmp")
        tmp.write_text(json.dumps(reg, ensure_ascii=False, indent=1), encoding="utf-8")
        os.replace(tmp, self._reg_path)

    def current_config(self) -> dict:
        act = self.app.settings.get("evolution.active", None) or {}
        cfg = json.loads(json.dumps(DEFAULT_CONFIG))
        cfg.update({k: v for k, v in act.items() if k in cfg})
        cfg["screen_examples"] = int(self.app.settings.get("computer.examples", cfg["screen_examples"]) or 0)
        return cfg

    def register(self, kind: str, config: dict, note: str = "", parent: str = "", status: str = "candidate",
                 approved: bool = False, extra: dict | None = None) -> dict:
        if kind not in KIND_AR:
            raise ValueError(f"kind must be one of {', '.join(KIND_AR)}")
        with self._lock:
            reg = self._registry()
            vid = f"v{len(reg['versions']) + 1}"
            reg["versions"][vid] = {"id": vid, "kind": kind, "kind_ar": KIND_AR[kind], "config": config, "note": note,
                                    "parent": parent or reg.get("production", ""), "status": status, "approved": approved,
                                    "created": _now(), "evals": [], "validated": {}, **(extra or {})}
            if status == "production":
                reg["production"] = vid
            self._save_registry(reg)
        self.app.audit.record("evolution_register", version=vid, kind=kind, note=note[:200])
        return reg["versions"][vid]

    def versions(self) -> list:
        reg = self._registry()
        return sorted(reg["versions"].values(), key=lambda v: v["created"], reverse=True)

    def version(self, vid: str) -> dict:
        v = self._registry()["versions"].get(vid)
        if v is None:
            raise KeyError(f"unknown version {vid}")
        return v

    def _update_version(self, vid: str, **upd):
        with self._lock:
            reg = self._registry()
            reg["versions"][vid].update(upd)
            self._save_registry(reg)

    def production(self) -> dict:
        reg = self._registry()
        return reg["versions"].get(reg.get("production", ""), {})

    # ================================================================== evaluation engine
    def _client(self, cfg: dict):
        m = cfg.get("model") or {}
        if m.get("local_dir"):
            return LocalHFClient(m["local_dir"])
        models = getattr(self.app, "models", None)
        if m.get("provider") and models is not None:
            if m["provider"] in models._cfg()["items"]:
                return models._build(m["provider"])
            raise RuntimeError(f"provider '{m['provider']}' is not configured on this computer")
        if m.get("level") and models is not None and models.level_map():
            cl = models.client("chat", level=m["level"])
            if cl is not None:
                return cl
        cl = getattr(self.app, "llm", None)
        if cl is None:
            raise RuntimeError("no model is connected")
        return cl

    def evaluate(self, target: str | dict, suites=None, split: str = "test", limit: int = 0, job: dict | None = None) -> dict:
        """Score one version (or a config) on frozen suites. split: dev | test | all."""
        if isinstance(target, str):
            v = self.version(target)
            cfg, vid = v["config"], target
        else:
            cfg, vid = target, ""
        suites = [s for s in (suites or SUITES) if s in SUITES]
        needs_model = any(s != "memory" for s in suites)
        llm = _LevelOnly(self._client(cfg)) if needs_model else None
        rid = "run-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        run = {"id": rid, "version": vid, "config": cfg, "config_hash": _sha(cfg), "split": split, "started": _now(),
               "model": getattr(llm, "model", "") if llm is not None else "", "suites": {}, "calls": 0, "errors": 0}
        total_items = 0
        plan = []
        for s in suites:
            items, sha = load_suite(s)
            items = [i for i in items if split == "all" or i["split"] == split]
            if limit:
                items = items[:limit]
            plan.append((s, items, sha))
            total_items += len(items)
        done = 0
        for s, items, sha in plan:
            res = []
            for it in items:
                if job is not None and job.get("cancel"):
                    break
                t0 = _now()
                waits = list(self.app.settings.get("evolution.retry_waits", [8, 25]) or [])
                while True:
                    try:
                        score, answer, note = getattr(self, f"_eval_{s}")(it, cfg, llm)
                        err = ""
                        break
                    except Exception as e:  # noqa: BLE001
                        err = f"{type(e).__name__}: {str(e)[:200]}"
                        if TRANSIENT.search(err) and not DAILY_LIMIT.search(err) and waits:
                            time.sleep(float(waits.pop(0)))   # busy or rate-limited server: wait and ask again
                            run["calls"] += 1
                            continue
                        score, answer, note = 0.0, "", ""
                        run["errors"] += 1
                        break
                if err and DAILY_LIMIT.search(err):
                    run["stopped"] = "the account's daily balance is used up"
                run["calls"] += s != "memory"
                pace = float(self.app.settings.get("evolution.pace_seconds", 0) or 0)
                if pace and s != "memory":
                    time.sleep(pace)                       # stay under the server's requests-per-minute limit
                res.append({"id": it["id"], "tag": it.get("tag", ""), "score": round(float(score), 3), "answer": str(answer)[:400],
                            "note": note, "error": err, "seconds": round(_now() - t0, 2)})
                done += 1
                if job is not None:
                    job["progress"] = round(done / max(1, total_items), 3)
                    job["now"] = f"{SUITE_AR[s]} {done}/{total_items}"
                if run.get("stopped"):
                    break
            ok = [r for r in res if not r["error"]]           # answers the model actually gave
            tags: dict = {}
            for r in ok:
                tags.setdefault(r["tag"], []).append(r["score"])
            run["suites"][s] = {"score": round(100 * sum(r["score"] for r in ok) / max(1, len(ok)), 1), "n": len(res),
                                "n_valid": len(ok), "errors": len(res) - len(ok), "dataset": sha,
                                "by_tag": {k: round(100 * sum(v) / len(v), 1) for k, v in tags.items()}, "items": res}
            if run.get("stopped"):
                break
        scored = [x["score"] for x in run["suites"].values() if x["n_valid"]]
        run["overall"] = round(sum(scored) / max(1, len(scored)), 1)
        run["finished"] = _now()
        (self.dir / "runs" / f"{rid}.json").write_text(json.dumps(run, ensure_ascii=False, indent=1), encoding="utf-8")
        if vid:
            v = self.version(vid)
            self._update_version(vid, evals=(v.get("evals") or [])[-19:] + [{"run": rid, "split": split, "overall": run["overall"],
                                                                             "suites": {k: x["score"] for k, x in run["suites"].items()},
                                                                             "t": run["finished"]}])
        self.app.audit.record("evolution_eval", run=rid, version=vid, overall=run["overall"])
        self.app.events.emit("evolution", what="eval", run=rid, overall=run["overall"])
        return run

    # ---- one item of each suite
    def _sys_agent(self, cfg) -> str:
        from ..agent.prompts import system_prompt
        return system_prompt(self.app, [], learned=(cfg.get("prompt") or {}).get("agent", ""))   # this version's, never production's

    def _eval_screen(self, it, cfg, llm):
        from ..control.computer import SYSTEM, parse_action, pick_examples, seed_examples
        sysmsg = SYSTEM + ("\n" + cfg["prompt"]["screen"] if (cfg.get("prompt") or {}).get("screen") else "")
        msgs = [{"role": "system", "content": sysmsg}]
        for pair in pick_examples(it["input"], seed_examples(), int(cfg.get("screen_examples") or 0)):
            msgs += [{"role": "user", "content": "(example)\n" + pair[0]["content"]}, dict(pair[1])]
        msgs.append({"role": "user", "content": it["input"]})
        text = llm.chat(msgs, temperature=0.1, max_tokens=700).content or ""
        return _judge_screen(parse_action(text), it["expect"]), text, ""

    def _eval_tools(self, it, cfg, llm):
        schemas = [self.app.tools.get(n).schema() for n in TOOL_SET if self.app.tools.get(n) is not None]
        msgs = [{"role": "system", "content": self._sys_agent(cfg) + "\nThis is a single-step check: call the ONE tool you would use first."},
                {"role": "user", "content": it["input"]}]
        res = llm.chat(msgs, tools=schemas, temperature=0.0, max_tokens=600)
        first = res.tool_calls[0].name if res.tool_calls else ""
        return (1.0 if first in it["expect"]["tools"] else 0.0), first or (res.content or "")[:200], ""

    def _eval_reasoning(self, it, cfg, llm):
        add = (cfg.get("prompt") or {}).get("agent", "")
        msgs = [{"role": "system", "content": "Solve the problem step by step, briefly. End with a last line 'ANSWER: <number>'." +
                 ("\n" + add if add else "")}, {"role": "user", "content": it["input"]}]
        text = llm.chat(msgs, temperature=0.0, max_tokens=900).content or ""
        got = _last_number(text)
        return (1.0 if got is not None and float(got) == float(it["expect"]["number"]) else 0.0), text[-300:], f"got {got}"

    def _eval_coding(self, it, cfg, llm):
        add = (cfg.get("prompt") or {}).get("agent", "")
        msgs = [{"role": "system", "content": "You are a careful Python engineer." + ("\n" + add if add else "")},
                {"role": "user", "content": it["input"]}]
        text = llm.chat(msgs, temperature=0.0, max_tokens=1200).content or ""
        m = re.search(r"```(?:python)?\s*\n(.*?)```", text, re.S)
        code = m.group(1) if m else text
        score, note = _run_python_tests(code, it["expect"]["tests"])
        return score, code[:400], note

    def _eval_planning(self, it, cfg, llm):
        from ..agent.genesis import PLAN_PROMPT
        add = (cfg.get("prompt") or {}).get("agent", "")
        text = llm.chat([{"role": "user", "content": PLAN_PROMPT + it["input"] + ("\n\n" + add if add else "")}],
                        temperature=0.2, max_tokens=2000).content or ""
        score, note = _grade_plan(text, it["expect"]["cover"])
        return score, text[:400], note

    def _eval_memory(self, it, cfg, llm):
        store = self._memory_bench()
        k = int(cfg.get("memory_k") or 4)
        hits = store.search(it["input"], limit=k)
        ok = any(h.get("content") == it["expect"]["fact"] for h in hits)
        return (1.0 if ok else 0.0), " | ".join(h.get("content", "")[:60] for h in hits), f"top {k}"

    def _memory_bench(self):
        """A private memory store with the benchmark facts (never the user's real memory)."""
        with self._lock:
            return self._memory_bench_locked()

    def _memory_bench_locked(self):
        if getattr(self, "_mem", None) is None:
            from types import SimpleNamespace

            from ..core.db import DB
            from ..memory.store import MemoryStore
            d = Path(tempfile.mkdtemp(prefix="wonba-evo-mem-"))
            db = DB(d / "m.db")
            st = MemoryStore(SimpleNamespace(db=db, events=SimpleNamespace(emit=lambda *a, **k: None)))
            for f in json.loads((SUITE_DIR / "memory_facts.json").read_text(encoding="utf-8")):
                st.remember(f, kind="fact")
            self._mem = st
        return self._mem

    # ================================================================== weaknesses and experiments
    def weaknesses(self, run_id: str) -> dict:
        run = self.run(run_id)
        out = []
        for s, x in run["suites"].items():
            fails = [i for i in x["items"] if i["score"] < 1 and not i.get("error")]   # a server error is not a weakness
            weak_tags = sorted(x["by_tag"].items(), key=lambda kv: kv[1])[:3]
            out.append({"suite": s, "suite_ar": SUITE_AR[s], "score": x["score"], "weak_tags": weak_tags,
                        "errors": x.get("errors", 0), "n_valid": x.get("n_valid", x["n"]),
                        "failures": [{"id": i["id"], "tag": i["tag"], "answer": i["answer"][:160], "note": i["note"], "error": i["error"]}
                                     for i in fails[:5]]})
        out = [w for w in out if w["n_valid"]]
        out.sort(key=lambda w: w["score"])
        return {"run": run_id, "overall": run["overall"], "weakest": out}

    def run(self, run_id: str) -> dict:
        f = self.dir / "runs" / f"{run_id}.json"
        if not re.fullmatch(r"run-[0-9a-z-]{8,40}", run_id or "") or not f.exists():
            raise KeyError(f"unknown run {run_id}")
        return json.loads(f.read_text(encoding="utf-8"))

    def runs(self, limit: int = 30) -> list:
        fs = sorted((self.dir / "runs").glob("run-*.json"), reverse=True)[:limit]
        out = []
        for f in fs:
            r = json.loads(f.read_text(encoding="utf-8"))
            out.append({k: r.get(k) for k in ("id", "version", "split", "overall", "model", "calls", "errors", "started")} |
                       {"suites": {k: v["score"] for k, v in r["suites"].items()}})
        return out

    def propose(self, run_id: str) -> list:
        """Candidate versions aimed at the weaknesses of a run of the production version. Nothing is deployed."""
        prod = self.production()
        base = json.loads(json.dumps(prod["config"]))
        w = self.weaknesses(run_id)
        prompts, settings = [], []
        weakest = [x for x in w["weakest"] if x["score"] < 95]
        for x in weakest[:2]:
            if x["suite"] == "memory":
                cfg = json.loads(json.dumps(base))
                cfg["memory_k"] = int(base.get("memory_k") or 4) + 3
                settings.append(("agent", cfg, f"استرجاع أوسع من الذاكرة (أعلى {cfg['memory_k']} بدل {base.get('memory_k', 4)}) لتحسين {x['suite_ar']}"))
                continue                                   # retrieval does not use the model: instructions cannot help it
            if x["suite"] == "screen":
                cfg = json.loads(json.dumps(base))
                cfg["screen_examples"] = 0 if int(base.get("screen_examples") or 0) else 3
                settings.append(("agent", cfg, f"التحكم بالشاشة {'بدون' if cfg['screen_examples'] == 0 else 'مع'} أمثلة مشابهة"))
            add = self._optimise_prompt(run_id, x["suite"])
            if add:
                cfg = json.loads(json.dumps(base))
                key = "screen" if x["suite"] == "screen" else "agent"
                cfg["prompt"][key] = (cfg["prompt"].get(key, "") + "\n" + add).strip()
                prompts.append(("agent", cfg, f"تعليمات محسّنة لـ {x['suite_ar']} (مولّدة من أخطاء قسم التطوير فقط)"))
        ideas = prompts + settings
        models = getattr(self.app, "models", None)
        if models is not None and models.level_map():
            cur = (base.get("model") or {}).get("level") or "medium"
            alt = "strong" if cur != "strong" else "max"
            cfg = json.loads(json.dumps(base))
            cfg["model"] = {"provider": "", "level": alt}
            ideas.append(("model", cfg, f"تجربة مستوى «{alt}» الموجود بدل «{cur}» (بدون تدريب)"))
        out = []
        for kind, cfg, note in ideas:
            out.append(self.register(kind, cfg, note, parent=prod.get("id", ""), extra={"from_run": run_id}))
        return out

    def _optimise_prompt(self, run_id: str, suite: str) -> str:
        """Prompt optimisation: the model reads the DEV failures of one suite and writes short extra instructions.
        Only dev items are shown, so the test split stays a fair judge."""
        try:
            prod = self.production()
            dev = self.evaluate(prod["id"], [suite], split="dev", limit=8)
            fails = [i for i in dev["suites"][suite]["items"] if i["score"] < 1 and not i.get("error")][:5]
            if not fails:
                return ""
            items = {i["id"]: i for i in load_suite(suite)[0]}
            cases = "\n\n".join(f"TASK: {items[f['id']]['input'][:700]}\nEXPECTED: {json.dumps(items[f['id']]['expect'], ensure_ascii=False)[:300]}\n"
                                f"GOT: {f['answer'][:300]}" for f in fails)
            llm = self._client(prod["config"])
            res = llm.chat([{"role": "user", "content":
                             "An AI agent failed these tasks. Write at most 6 short, general rules (one per line, imperative, "
                             "no task-specific answers) that would have prevented these mistakes. Rules only.\n\n" + cases}],
                           temperature=0.2, max_tokens=500)
            rules = [r.strip(" -•*\t") for r in (res.content or "").splitlines() if len(r.strip()) > 8][:6]
            return "Extra rules (learned from evaluation):\n" + "\n".join(f"- {r}" for r in rules) if rules else ""
        except Exception:  # noqa: BLE001
            return ""

    def compare(self, a_run: str, b_run: str) -> dict:
        """Paired comparison of two runs on the same items (production first, candidate second)."""
        A, B = self.run(a_run), self.run(b_run)
        out = {"a": a_run, "b": b_run, "suites": {}, "wins": 0, "losses": 0, "ties": 0, "excluded": 0}
        for s in sorted(set(A["suites"]) & set(B["suites"])):
            if A["suites"][s]["dataset"] != B["suites"][s]["dataset"]:
                continue
            ia = {i["id"]: i["score"] for i in A["suites"][s]["items"] if not i.get("error")}
            ib = {i["id"]: i["score"] for i in B["suites"][s]["items"] if not i.get("error")}
            every = {i["id"] for i in A["suites"][s]["items"]} & {i["id"] for i in B["suites"][s]["items"]}
            common = sorted(set(ia) & set(ib))
            w = sum(1 for i in common if ib[i] > ia[i])
            lo = sum(1 for i in common if ib[i] < ia[i])
            a = round(100 * sum(ia[i] for i in common) / max(1, len(common)), 1)
            b = round(100 * sum(ib[i] for i in common) / max(1, len(common)), 1)
            valid = len(common) >= max(1, (len(every) + 1) // 2)    # at least half the items answered on both sides
            out["suites"][s] = {"a": a, "b": b, "delta": round(b - a, 1), "n": len(common), "excluded": len(every) - len(common),
                                "wins": w, "losses": lo, "p": round(sign_test(w, lo), 3), "valid": valid}
            out["excluded"] += len(every) - len(common)
            if valid:
                out["wins"] += w
                out["losses"] += lo
                out["ties"] += len(common) - w - lo
        judged = {s: x for s, x in out["suites"].items() if x["valid"]}
        out["delta"] = round(sum(x["delta"] for x in judged.values()) / max(1, len(judged)), 1)
        out["p"] = round(sign_test(out["wins"], out["losses"]), 3)
        tol = float(self.app.settings.get("evolution.tolerance", 5) or 5)
        out["regressions"] = [s for s, x in judged.items() if regressed(x["delta"], x["wins"], x["losses"], tol)]
        out["not_judged"] = [s for s, x in out["suites"].items() if not x["valid"]]
        if not judged:
            out["verdict"] = "inconclusive"
        elif out["regressions"]:
            out["verdict"] = "regression"
        elif out["delta"] > 0 and out["p"] < 0.05:
            out["verdict"] = "better"
        elif out["delta"] > 0:
            out["verdict"] = "maybe_better"
        else:
            out["verdict"] = "not_better"
        return out

    def experiment(self, candidate: str, suites=None, limit: int = 0, job: dict | None = None, baseline: str = "",
                   baseline_run: str = "") -> dict:
        """Production (or any baseline version) vs candidate on the same test items; the result and its report are kept.
        baseline_run: a test-split run of that baseline to reuse instead of measuring it again (saves model calls)."""
        prod = self.version(baseline) if baseline else self.production()
        suites = suites or SUITES
        if baseline_run:
            ra = self.run(baseline_run)
            if ra.get("version") != prod["id"] or ra.get("split") != "test":
                raise ValueError(f"{baseline_run} is not a test-split run of {prod['id']}")
        else:
            ra = self.evaluate(prod["id"], suites, "test", limit, job=job)
        rb = self.evaluate(candidate, suites, "test", limit, job=job)
        cmp_ = self.compare(ra["id"], rb["id"])
        eid = "exp-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        exp = {"id": eid, "production": prod["id"], "baseline_is_production": prod["id"] == self.production().get("id"),
               "candidate": candidate, "runs": [ra["id"], rb["id"]], "compare": cmp_, "t": _now(),
               "reused_baseline": bool(baseline_run)}
        (self.dir / "experiments" / f"{eid}.json").write_text(json.dumps(exp, ensure_ascii=False, indent=1), encoding="utf-8")
        self._update_version(candidate, last_experiment=eid, verdict=cmp_["verdict"])
        exp["report"] = self.write_report(eid)
        return exp

    # ================================================================== deployment and regressions
    def promote(self, vid: str, reason: str = "", task_id: str = "") -> dict:
        """Production changes only with the user's approval, and only for a version that beat or matched production
        on the test split without regressions."""
        v = self.version(vid)
        exp_id = v.get("last_experiment")
        if not exp_id:
            return {"ok": False, "error": "run an experiment for this version first (it must be compared with production)"}
        exp = json.loads((self.dir / "experiments" / f"{exp_id}.json").read_text(encoding="utf-8"))
        if exp["compare"]["verdict"] == "regression":
            return {"ok": False, "error": "this version regressed on: " + ", ".join(exp["compare"]["regressions"])}
        if exp["production"] != self.production().get("id"):
            return {"ok": False, "error": f"the experiment compared with {exp['production']}, but production is now "
                                          f"{self.production().get('id')}: run the experiment again"}
        c = exp["compare"]
        dec = self.app.approvals.request(
            "evolution_deploy", Assessment({"system_change"}, [f"يضع الإصدار {vid} في العمل الفعلي ({v['kind_ar']})"]),
            f"اعتماد الإصدار {vid} للعمل الفعلي ({v['kind_ar']}): {v['note'][:140]} — النتيجة {c['delta']:+} نقطة، p={c['p']}",
            {"version": vid, "kind": v["kind"], "experiment": exp_id, "verdict": c["verdict"]}, task_id or f"evo-{vid}")
        if not dec.approved:
            return {"ok": False, "error": f"not approved: {dec.reason or dec.mode}"}
        return self._deploy(vid, "user", reason or "approved by the user", approved=True,
                            validated={k: x["b"] for k, x in c["suites"].items()}, validated_run=exp["runs"][1])

    def _deploy(self, vid: str, by: str, reason: str, approved: bool, validated: dict | None = None,
                validated_run: str = "") -> dict:
        v = self.version(vid)
        cfg = v["config"]
        with self._lock:
            reg = self._registry()
            old = reg.get("production", "")
            if old and old in reg["versions"]:
                reg["versions"][old]["status"] = "archived"
            reg["versions"][vid]["status"] = "production"
            reg["versions"][vid]["approved"] = reg["versions"][vid].get("approved") or approved
            if validated:
                reg["versions"][vid]["validated"] = validated
                reg["versions"][vid]["validated_run"] = validated_run
            reg["production"] = vid
            reg["history"].append({"t": _now(), "from": old, "to": vid, "by": by, "reason": reason})
            self._save_registry(reg)
        self.apply(cfg)
        self.app.audit.record("evolution_deploy", version=vid, previous=old, by=by, reason=reason)
        self.app.events.emit("evolution", what="deploy", version=vid, by=by)
        return {"ok": True, "production": vid, "previous": old, "by": by}

    def apply(self, cfg: dict):
        """What production means in practice: the agent's extra instructions, the screen planner's instructions and
        examples, how much memory is retrieved, and (for model/fine-tuned versions) which model answers."""
        s = self.app.settings
        s.set("evolution.active", {"prompt": cfg.get("prompt") or {}, "memory_k": int(cfg.get("memory_k") or 4),
                                   "model": cfg.get("model") or {}, "knowledge": cfg.get("knowledge", "")})
        s.set("computer.examples", int(cfg.get("screen_examples") or 0))
        prov = (cfg.get("model") or {}).get("provider")
        models = getattr(self.app, "models", None)
        if prov and models is not None and prov in models._cfg()["items"]:
            models.set_default(prov)
            try:
                self.app.llm = models.client("chat")
            except Exception:  # noqa: BLE001
                pass
        if cfg.get("knowledge"):
            self._restore_knowledge(cfg["knowledge"])

    def rollback(self, vid: str) -> dict:
        v = self.version(vid)
        if not v.get("approved"):
            return {"ok": False, "error": "only a version that was approved before can be restored"}
        dec = self.app.approvals.request("evolution_deploy", Assessment({"system_change"}, [f"يرجّع الإصدار {vid} للعمل الفعلي"]),
                                         f"استرجاع الإصدار {vid}: {v['note'][:160]}", {"version": vid}, f"evo-rb-{vid}")
        if not dec.approved:
            return {"ok": False, "error": f"not approved: {dec.reason or dec.mode}"}
        return self._deploy(vid, "user", "rollback", approved=True)

    def regression_check(self, suites=None, limit: int = 0, job: dict | None = None) -> dict:
        """Re-score production on the test split and compare, item by item, with the run it was validated on."""
        prod = self.production()
        base_run = prod.get("validated_run", "")
        try:
            base = self.run(base_run) if base_run else None
        except (OSError, KeyError):
            base = None
        suites = [s for s in (suites or (list(base["suites"]) if base else ["screen", "tools", "reasoning", "memory"])) if s in SUITES]
        run = self.evaluate(prod["id"], suites, "test", limit, job=job)
        out = {"ok": True, "run": run["id"], "production": prod["id"], "validated_run": base_run, "suites": {}, "drops": {}}
        if base is None:
            self._update_version(prod["id"], validated={s: run["suites"][s]["score"] for s in suites}, validated_run=run["id"])
            out.update(regression=False, note="first measurement: kept as this version's validated baseline")
            self._log_check(out)
            return out
        tol = float(self.app.settings.get("evolution.tolerance", 5) or 5)
        for s in suites:
            if s not in base["suites"]:
                continue
            ia = {i["id"]: i["score"] for i in base["suites"][s]["items"] if not i.get("error")}
            ib = {i["id"]: i["score"] for i in run["suites"][s]["items"] if not i.get("error")}
            common = sorted(set(ia) & set(ib))
            asked = {i["id"] for i in run["suites"][s]["items"]} & {i["id"] for i in base["suites"][s]["items"]}
            if not common or len(common) < max(1, (len(asked) + 1) // 2):
                out.setdefault("not_judged", []).append(s)      # too many connection errors to judge this part
                continue
            a = round(100 * sum(ia[i] for i in common) / len(common), 1)
            b = round(100 * sum(ib[i] for i in common) / len(common), 1)
            w = sum(1 for i in common if ib[i] > ia[i])
            lo = sum(1 for i in common if ib[i] < ia[i])
            out["suites"][s] = {"validated": a, "now": b, "delta": round(b - a, 1), "n": len(common), "better": w, "worse": lo}
            if regressed(b - a, w, lo, tol):
                out["drops"][s] = round(b - a, 1)
        out["regression"] = bool(out["drops"])
        if out["regression"]:
            out["restore"] = self._auto_restore(run, suites, limit, job)
        self._log_check(out)
        self.app.audit.record("evolution_regression_check", **{k: out[k] for k in ("production", "regression", "drops")})
        return out

    def _log_check(self, out: dict):
        out["t"] = _now()
        hist = (self.app.db.kv_get("evolution:checks", []) or [])[-29:]
        self.app.db.kv_set("evolution:checks", hist + [{k: out.get(k) for k in ("t", "run", "production", "regression", "drops",
                                                                                 "suites", "restore", "note")}])

    def checks(self) -> list:
        return list(reversed(self.app.db.kv_get("evolution:checks", []) or []))

    def _auto_restore(self, run: dict, suites, limit, job) -> dict:
        """After a regression: score the earlier APPROVED versions on the same items; if one is better now, restore it
        (when the setting allows; the user approved it before) and tell the user. A new, never-approved version is
        never deployed this way."""
        prod = self.production()
        hist = [h["from"] for h in reversed(self._registry()["history"]) if h.get("from")]
        cands = [v for v in dict.fromkeys(hist) if v != prod["id"] and self.version(v).get("approved")][:3]
        best, best_score = None, run["overall"]
        for vid in cands:
            r = self.evaluate(vid, suites, "test", limit, job=job)
            if r["overall"] > best_score:
                best, best_score = vid, r["overall"]
        if not best:
            return {"restored": False, "why": "no earlier approved version does better now"}
        if not self.app.settings.get("evolution.auto_restore", True):
            return {"restored": False, "recommend": best, "score": best_score, "why": "auto-restore is off: restore it by hand"}
        self._deploy(best, "auto-restore", f"regression of {prod['id']}: {best} scores {best_score} vs {run['overall']}", approved=True)
        self.app.events.emit("assistant_message", task_id="", final=False,
                             text=f"🧬 لاحظت تراجعاً في الإصدار {prod['id']}، فرجّعت تلقائياً الإصدار المعتمد سابقاً {best} (درجته الآن {best_score}).")
        return {"restored": True, "to": best, "score": best_score}

    # ================================================================== knowledge versions
    def snapshot_knowledge(self, note: str = "") -> dict:
        """A versioned copy of what WONBA has learned as data (proven screen steps and the skills' on/off state)."""
        kid = "k-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        d = self.dir / "knowledge" / kid
        d.mkdir(parents=True)
        ex = self.app.settings.sub("computer") / "examples.jsonl"
        n = 0
        if ex.exists():
            shutil.copy2(ex, d / "examples.jsonl")
            n = len([x for x in ex.read_text(encoding="utf-8").splitlines() if x.strip()])
        skills = self.app.db.kv_get("skills_state", {}) or {}
        (d / "skills_state.json").write_text(json.dumps(skills), encoding="utf-8")
        cfg = json.loads(json.dumps(self.production().get("config") or DEFAULT_CONFIG))
        cfg["knowledge"] = kid
        return self.register("knowledge", cfg, note or f"لقطة معرفة: {n} خطوة مثبتة، {len(skills)} إعداد مهارات",
                             extra={"knowledge_items": n})

    def _restore_knowledge(self, kid: str):
        d = self.dir / "knowledge" / kid
        if not d.is_dir():
            return
        if (d / "examples.jsonl").exists():
            shutil.copy2(d / "examples.jsonl", self.app.settings.sub("computer") / "examples.jsonl")
        if (d / "skills_state.json").exists():
            self.app.db.kv_set("skills_state", json.loads((d / "skills_state.json").read_text(encoding="utf-8")))

    # ================================================================== training pipeline (real weights)
    def build_dataset(self, sources=("synthetic_screen",), synthetic: int = 400) -> dict:
        """A training set from chosen sources; it can be used only after the user approves it."""
        sys.path.insert(0, str(HERE.parents[1] / "scripts" / "train"))
        rows, counts = [], {}
        if "proven_steps" in sources:
            ex = self.app.settings.sub("computer") / "examples.jsonl"
            got = [json.loads(x) for x in ex.read_text(encoding="utf-8").splitlines() if x.strip()] if ex.exists() else []
            rows += got
            counts["proven_steps"] = len(got)
        if "synthetic_screen" in sources:
            try:
                import random

                from make_dataset import example
            except ImportError:
                example = None
            if example is not None:
                r = random.Random(20260101)                    # never the seeds of the evaluation suites
                test_inputs = {i["input"] for i in load_suite("screen")[0]}
                got = [e for e in (example(r) for _ in range(int(synthetic))) if e["messages"][1]["content"] not in test_inputs]
                rows += got
                counts["synthetic_screen"] = len(got)
        did = "ds-" + time.strftime("%Y%m%d-%H%M%S") + "-" + uuid.uuid4().hex[:4]
        f = self.dir / "datasets" / f"{did}.jsonl"
        f.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
        man = {"id": did, "file": str(f), "rows": len(rows), "sources": counts, "sha": hashlib.sha256(f.read_bytes()).hexdigest()[:16],
               "approved": False, "created": _now()}
        (self.dir / "datasets" / f"{did}.json").write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
        return man

    def approve_dataset(self, did: str) -> dict:
        mp = self.dir / "datasets" / f"{did}.json"
        man = json.loads(mp.read_text(encoding="utf-8"))
        dec = self.app.approvals.request("evolution_dataset", Assessment({"dataset_use"}, ["يستخدم هذه البيانات لتدريب نموذج (تتغير أوزانه)"]),
                                         f"استخدام مجموعة البيانات {did} للتدريب: {man['rows']} مثال من {', '.join(man['sources'])}",
                                         {"dataset": did, "sources": man["sources"]}, f"evo-ds-{did}")
        if not dec.approved:
            return {"ok": False, "error": f"not approved: {dec.reason or dec.mode}"}
        man["approved"] = True
        man["approved_at"] = _now()
        mp.write_text(json.dumps(man, ensure_ascii=False, indent=1), encoding="utf-8")
        return {"ok": True, **man}

    def datasets(self) -> list:
        return [json.loads(f.read_text(encoding="utf-8")) for f in sorted((self.dir / "datasets").glob("ds-*.json"), reverse=True)]

    def training_ready(self) -> dict:
        import importlib.util
        need = {m: importlib.util.find_spec(m) is not None for m in ("torch", "transformers", "peft")}
        gpu = False
        if need["torch"]:
            try:
                import torch
                gpu = bool(torch.cuda.is_available())
            except Exception:  # noqa: BLE001
                gpu = False
        return {"ready": all(need.values()), "libraries": need, "gpu": gpu,
                "how": "pip install torch transformers peft accelerate (a GPU is optional; CPU works for small models), "
                       "or use the project's cloud training workflow (train-model)"}

    def train(self, did: str, base: str = "Qwen/Qwen3.5-0.8B", epochs: float = 1.0, budget: float = 120, job: dict | None = None) -> dict:
        man = json.loads((self.dir / "datasets" / f"{did}.json").read_text(encoding="utf-8"))
        if not man.get("approved"):
            return {"ok": False, "error": "this dataset is not approved for training"}
        st = self.training_ready()
        if not st["ready"]:
            return {"ok": False, "error": "this computer cannot train yet", **st}
        out = self.dir / "models" / f"ft-{time.strftime('%Y%m%d-%H%M%S')}-{uuid.uuid4().hex[:4]}"
        argv = ["--base", base, "--data", man["file"], "--out", str(out), "--epochs", str(epochs), "--budget", str(budget)]
        if job is not None:
            job["now"] = f"تدريب {base} على {man['rows']} مثال (حد الوقت {budget} دقيقة)"
        from . import trainer
        trainer.main(argv)
        info = json.loads((out / "train-info.json").read_text(encoding="utf-8"))
        cfg = json.loads(json.dumps(self.production().get("config") or DEFAULT_CONFIG))
        cfg["model"] = {"provider": "", "level": "", "local_dir": str(out / "merged"), "base": base}
        v = self.register("finetuned", cfg, f"LoRA على {base} بمجموعة {did} ({info.get('examples_seen')} مثال، {info.get('minutes')} دقيقة)",
                          extra={"dataset": did, "dataset_sha": man.get("sha"),
                                 "train_info": {k: info.get(k) for k in ("examples_seen", "minutes", "device", "stopped_early")}})
        before = self.base_model_version(base)
        return {"ok": True, "version": v["id"], "base_version": before["id"], "model_dir": str(out / "merged"),
                "info": {k: x for k, x in info.items() if k != "loss_log"},
                "next": f"قارن {before['id']} (قبل التدريب) مع {v['id']} (بعد التدريب) على نفس عناصر قسم الاختبار"}

    def base_model_version(self, base: str) -> dict:
        """The open model with its original weights, as a version: the fair 'before training' side of a comparison."""
        for v in self.versions():
            if v["kind"] == "model" and (v["config"].get("model") or {}).get("local_dir") == base:
                return v
        cfg = json.loads(json.dumps(self.production().get("config") or DEFAULT_CONFIG))
        cfg["model"] = {"provider": "", "level": "", "local_dir": base, "base": base}
        return self.register("model", cfg, f"النموذج المفتوح {base} بأوزانه الأصلية (قبل التدريب)")

    # ================================================================== reports and jobs
    def write_report(self, eid: str) -> str:
        exp = json.loads((self.dir / "experiments" / f"{eid}.json").read_text(encoding="utf-8"))
        c = exp["compare"]
        cand = self.version(exp["candidate"])
        prod = self.version(exp["production"])
        verdict = {"better": "أفضل بفرق مؤكد إحصائياً", "maybe_better": "أفضل لكن الفرق غير مؤكد (عينة صغيرة)",
                   "not_better": "ليس أفضل", "inconclusive": "غير حاسم: أخطاء اتصال كثيرة، لازم يُعاد القياس",
                   "regression": "تراجع في: " + ", ".join(SUITE_AR.get(s, s) for s in c["regressions"])}[c["verdict"]]
        lines = [f"# تقرير تجربة {eid}", "",
                 f"- **المرشّح:** {cand['id']} — {cand['note']}", f"- **نوع التغيير:** {cand['kind_ar']}",
                 (f"- **الإنتاج الحالي:** {prod['id']} — {prod['kind_ar']}" if exp.get("baseline_is_production", True) else
                  f"- **المقارنة مع:** {prod['id']} — {prod['note']} ({prod['kind_ar']})"),
                 "- **البيانات:** نفس عناصر قسم الاختبار (test) للاثنين، والمجموعات مجمّدة ومعرّفة بالبصمة."
                 + (" (قياس الإنتاج مأخوذ من قياس اليوم نفسه بدل إعادته)" if exp.get("reused_baseline") else ""),
                 f"- **النتيجة:** {verdict} (الفرق المتوسط {c['delta']:+} نقطة، p={c['p']}، فوز {c['wins']} / خسارة {c['losses']} / تعادل {c['ties']})",
                 "", "| القسم | الإنتاج | المرشّح | الفرق | فوز/خسارة | p |", "|---|---|---|---|---|---|"]
        for s, x in c["suites"].items():
            lines.append(f"| {SUITE_AR.get(s, s)}{'' if x.get('valid', True) else ' (لم يُحكم: أخطاء اتصال)'} | {x['a']} | {x['b']} | "
                         f"{x['delta']:+} | {x['wins']}/{x['losses']} | {x['p']} |")
        if c.get("excluded"):
            lines += ["", f"استُبعد {c['excluded']} عنصر لأن الخادم ما رد عليها (ضغط أو حدود طلبات) — هذي مو أخطاء النموذج، "
                          "والمقارنة على العناصر اللي جاوب عليها الطرفين فقط."]
        honest = ("هذا تدريب أوزان حقيقي: النموذج المرشّح له أوزان جديدة." if cand["kind"] == "finetuned" else
                  "هذا ليس تدريباً للنموذج: أوزان النموذج لم تتغير، التغيير في " +
                  ("اختيار نموذج موجود." if cand["kind"] == "model" else
                   "البيانات والمعرفة." if cand["kind"] == "knowledge" else "التعليمات وإعدادات الوكيل."))
        nxt = ("الاعتماد للعمل الفعلي يحتاج موافقتك." if exp.get("baseline_is_production", True) else
               "لاعتماده للعمل الفعلي: شغّل تجربة مقابل الإصدار الحالي في الإنتاج أولاً، ثم وافق.")
        lines += ["", "**ملاحظة صادقة:** " + honest, "", nxt]
        p = self.dir / "reports" / f"{eid}.md"
        p.write_text("\n".join(lines), encoding="utf-8")
        return str(p)

    def reports(self) -> list:
        return [{"id": f.stem, "path": str(f), "t": f.stat().st_mtime} for f in sorted((self.dir / "reports").glob("*.md"), reverse=True)][:40]

    def start_job(self, kind: str, fn, *args, **kw) -> dict:
        jid = uuid.uuid4().hex[:8]
        job = {"id": jid, "kind": kind, "status": "running", "progress": 0.0, "now": "", "result": None, "error": "", "started": _now()}
        self.jobs[jid] = job

        def work():
            try:
                job["result"] = fn(*args, job=job, **kw)
                job["status"] = "done"
            except Exception as e:  # noqa: BLE001
                job["status"], job["error"] = "failed", f"{type(e).__name__}: {e}"
            job["finished"] = _now()
            self.app.events.emit("evolution", what="job", job=jid, status=job["status"])
        threading.Thread(target=work, daemon=True, name=f"evo-{kind}").start()
        return job

    def job(self, jid: str) -> dict:
        j = self.jobs.get(jid)
        if j is None:
            raise KeyError(f"unknown job {jid}")
        return j

    def cancel_job(self, jid: str) -> dict:
        j = self.job(jid)
        j["cancel"] = True
        return {"ok": True, "id": jid}

    def job_list(self) -> list:
        return sorted(self.jobs.values(), key=lambda j: j["started"], reverse=True)[:20]

    def set_options(self, **opts) -> dict:
        s = self.app.settings
        if "auto_restore" in opts:
            s.set("evolution.auto_restore", bool(opts["auto_restore"]))
        if "tolerance" in opts:
            s.set("evolution.tolerance", max(1.0, min(30.0, float(opts["tolerance"]))))
        if "check_hours" in opts:
            s.set("evolution.check_hours", max(0.0, min(24 * 30, float(opts["check_hours"]))))
        if "check_limit" in opts:
            s.set("evolution.check_limit", max(1, min(20, int(opts["check_limit"]))))
        return {"ok": True, **self.options()}

    def options(self) -> dict:
        s = self.app.settings
        return {"auto_restore": bool(s.get("evolution.auto_restore", True)), "tolerance": float(s.get("evolution.tolerance", 5) or 5),
                "check_hours": float(s.get("evolution.check_hours", 24) or 0), "check_limit": int(s.get("evolution.check_limit", 4) or 4),
                "last_check": float(self.app.db.kv_get("evolution:last_check", 0) or 0)}

    def start_schedule(self):
        """Continuous evaluation: a short regression check of production every `check_hours` (0 turns it off)."""
        if getattr(self, "_sched", None) is not None:
            return
        self._sched_stop = threading.Event()

        def loop():
            while not self._sched_stop.wait(60):
                try:
                    self._tick()
                except Exception:  # noqa: BLE001
                    pass
        self._sched = threading.Thread(target=loop, daemon=True, name="evo-schedule")
        self._sched.start()

    def _tick(self, now: float | None = None) -> dict | None:
        """Re-check production every `check_hours`, counted from its last measurement. Nothing runs until the user has
        measured production once (the lab never spends the user's model balance on its own before that)."""
        o = self.options()
        now = now or _now()
        prod = self.production()
        if o["check_hours"] <= 0 or not prod.get("validated_run"):
            return None
        last = max([o["last_check"]] + [e.get("t", 0) for e in prod.get("evals") or [] if e.get("split") == "test"])
        if now - last < o["check_hours"] * 3600:
            return None
        if any(j["status"] == "running" for j in self.jobs.values()):
            return None
        try:
            self._client(self.production().get("config") or DEFAULT_CONFIG)
        except Exception:  # noqa: BLE001
            return None                                    # no model connected: nothing to measure
        self.app.db.kv_set("evolution:last_check", now)
        return self.start_job("check", self.regression_check, None, o["check_limit"])

    def status(self) -> dict:
        prod = self.production()
        return {"production": prod, "versions": len(self._registry()["versions"]), "suites": {s: len(load_suite(s)[0]) for s in SUITES},
                "suite_names": SUITE_AR, "kinds": KIND_AR, "training": self.training_ready(), **self.options()}

    def register_tools(self, reg):
        from ..agent.tools import Tool
        reg.register(Tool("evolution_status", "WONBA's improvement lab: the production version, its scores and the latest "
                          "evaluations (no change is made).", {"type": "object", "properties": {}},
                          lambda a, c: {**self.status(), "runs": self.runs(5)}, group="control"))


class LocalHFClient:
    """A locally fine-tuned model (transformers) answering like the other clients, for evaluation on this computer."""
    _cache: dict = {}

    def __init__(self, path: str):
        p = Path(path)
        self.path, self.model = path, "local:" + (p.parent.name if p.is_dir() else path)

    def chat(self, messages, tools=None, temperature=0.0, max_tokens=600, **kw):
        import torch

        from .trainer import load_model
        if self.path not in self._cache:
            tok, mdl, _ = load_model(self.path, torch.float32, "cpu")
            mdl.config.use_cache = True
            self._cache[self.path] = (tok, mdl.eval())
        tok, mdl = self._cache[self.path]
        try:
            prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True, enable_thinking=False)
        except TypeError:
            prompt = tok.apply_chat_template(messages, tokenize=False, add_generation_prompt=True)
        x = tok(prompt, return_tensors="pt", add_special_tokens=False)
        with torch.no_grad():
            y = mdl.generate(**x, max_new_tokens=int(max_tokens), do_sample=False, pad_token_id=tok.pad_token_id or tok.eos_token_id)
        text = tok.decode(y[0][x["input_ids"].shape[1]:], skip_special_tokens=True)
        return type("R", (), {"content": text, "tool_calls": []})()
