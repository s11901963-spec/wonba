"""Model inventory (System 3.1): every model WONBA uses, with what is known about it and whether WONBA can train it.

Sources, all real: the built-in llama.cpp catalog (wonba/llm/embedded.py: file, size, license, RAM, context), the
installed weight files (their manifest with sha256), the providers configured on this computer
(wonba/llm/providers.py), the server's five levels when the owner passes them (server rows), the server's free backup
models, and the trained versions in the model registry. Facts per family come from model_facts.json; what is not
verified says "unknown". An API-only model is never marked trainable: WONBA cannot change weights it does not hold.

The inventory names real models, so it is for the owner only (the server route and the dashboard check that).
"""
from __future__ import annotations

import json
import re
from pathlib import Path

from . import hardware

FACTS = json.loads((Path(__file__).with_name("model_facts.json")).read_text(encoding="utf-8"))["families"]
TRAINING_AR = {"lora": "قابل للتدريب (LoRA)", "not-here": "أوزان مفتوحة لكن الحجم أكبر من أجهزتنا", "none": "غير قابل للتدريب: واجهة برمجية فقط"}
BACKUP_MODELS = ("@cf/google/gemma-4-26b-a4b-it", "@cf/zai-org/glm-4.7-flash")     # server/src/fallback.ts AI_MODELS


def facts_for(model_id: str) -> dict:
    for f in FACTS:
        if re.search(f["match"], model_id or "", re.I):
            return {k: v for k, v in f.items() if k != "match"}
    return {"family": "unknown", "provider": "unknown", "open_weight": None, "license": "unknown", "architecture": "unknown",
            "context": "unknown", "training": "none", "why": "nothing is known about this model here, so it is not trained"}


def record(model_id: str, role: str, where: str, **extra) -> dict:
    f = facts_for(model_id)
    p = hardware.billions(model_id)
    trainable = f["training"] == "lora" and (p == 0 or p <= 2.0)
    if f["training"] == "lora" and p > 2.0:
        f = {**f, "training": "not-here", "why": f"open weights, but {p:g}B parameters do not fit LoRA on the free 16 GB runners"}
    return {"id": model_id, "role": role, "where": where, "params_b": p or None, **f, "trainable_here": trainable,
            "training_ar": TRAINING_AR.get(f["training"], ""), **extra}


def local_inventory(app=None) -> list[dict]:
    """The built-in local models (catalog + installed files) and the providers configured on this computer."""
    out = []
    try:
        from ..llm.embedded import CATALOG
        installed = {}
        if app is not None and getattr(app, "embedded", None) is not None:
            try:
                installed = {w.get("tier"): w for w in (app.embedded.status().get("weights") or [])}
            except Exception:  # noqa: BLE001
                installed = {}
        for tier, c in CATALOG.items():
            w = installed.get(tier) or {}
            out.append(record(c["repo"].split("/")[-1].removesuffix("-GGUF"), f"built-in local model, level {tier}", "local (llama.cpp)",
                              version=c["file"], license=c["license"], context=f"{c['ctx']} tokens (as WONBA starts it)",
                              hardware=f"{c['size_gb']} GB file, {c['min_ram_gb'] or 'any'} GB RAM", installed=bool(w),
                              sha256=w.get("sha256") or c.get("sha256") or ""))
    except Exception as e:  # noqa: BLE001
        out.append({"id": "embedded catalog", "error": f"{type(e).__name__}: {e}"})
    models = getattr(app, "models", None) if app is not None else None
    if models is not None:
        try:
            for pid, it in (models._cfg().get("items") or {}).items():
                local = bool(re.match(r"https?://(127\.0\.0\.1|localhost)", str(it.get("base_url", ""))))
                out.append(record(str(it.get("model") or pid), f"provider '{pid}' on this computer", "local" if local else "remote API",
                                  version=str(it.get("model") or ""), provider_id=pid))
        except Exception as e:  # noqa: BLE001
            out.append({"id": "providers", "error": f"{type(e).__name__}: {e}"})
    return out


def server_inventory(rows: list[dict]) -> list[dict]:
    """The server's level rows ({tier, kind, base_url, model, enabled, priority}) and its free backup models."""
    out = []
    for r in rows:
        host = re.sub(r"^https?://([^/]+).*$", r"\1", str(r.get("base_url") or "")) or ("Google" if r.get("kind") == "gemini" else "")
        out.append(record(str(r.get("model") or "(automatic)"), f"server level {r.get('tier')} (priority {r.get('priority', 0)})",
                          f"remote API ({host})", version=str(r.get("model") or "chosen automatically"), enabled=bool(r.get("enabled"))))
    for m in BACKUP_MODELS:
        out.append(record(m, "server last-resort backup (free daily allocation)", "remote (Cloudflare Workers AI)", version=m))
    return out


def trained_inventory(registry: dict) -> list[dict]:
    out = []
    for v in (registry or {}).get("versions") or []:
        base = ((registry.get("bases") or {}).get(v.get("base")) or {})
        out.append({"id": v["id"], "role": f"trained for {v.get('task')}", "where": "adapter file (CI artifact)",
                    "family": "WONBA trained", "provider": "WONBA", "open_weight": True, "license": base.get("license", "unknown"),
                    "architecture": f"LoRA adapter on {base.get('model', v.get('base'))}", "version": f"v{v.get('version')}",
                    "training": "lora", "trainable_here": True, "status": v.get("status"), "base": v.get("base")})
    return out


def inventory(app=None, server_rows=None, registry=None) -> dict:
    items = local_inventory(app) + (server_inventory(server_rows) if server_rows is not None else []) + trained_inventory(registry or {})
    return {"models": items, "trainable_here": [m["id"] for m in items if m.get("trainable_here")],
            "api_only": [m["id"] for m in items if m.get("open_weight") is False]}
