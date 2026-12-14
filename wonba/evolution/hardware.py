"""Hardware detection and a feasible training configuration (System 3.2).

`detect()` records what this machine really has: CPU cores and model, RAM (total and available), GPUs with their VRAM
(CUDA through torch or nvidia-smi, Apple MPS), free disk, and which training libraries are installed.

`plan_training(params_b, hw, ...)` chooses a configuration that fits that hardware, or refuses with the numbers:
  lora    LoRA adapter on the original weights (fp32 on a CPU, bf16 on a GPU); the original checkpoint is never changed
  qlora   LoRA on 4-bit weights: only with a CUDA GPU and bitsandbytes installed
  sft     full supervised fine-tuning (new weights): only when asked for and when weights, gradients and optimizer
          states fit; the result is a new checkpoint next to the original, never over it
A job that does not fit is refused. Nothing here starts paid cloud resources: a refusal says what is missing and that
a bigger machine needs the owner's permission.
"""
from __future__ import annotations

import importlib.util
import json
import os
import platform
import re
import shutil
import subprocess
from pathlib import Path

GB = 1024 ** 3
# Measured on GitHub's free 4-vCPU runner (Qwen3.5-0.8B, LoRA rank 16, fp32, about 1000 tokens per example):
# 13.4 seconds per example (train-compare run, 1254 examples in 280 minutes). Scaled by size, tokens and cores.
CPU_SECONDS_PER_EXAMPLE = 13.4
CPU_REF = {"params_b": 0.8, "tokens": 1000, "cores": 4}
MIN_EXAMPLES = 60            # fewer examples than this in the time budget is not a useful training run


def _ram() -> tuple[float, float]:
    """(total GB, available GB)."""
    try:
        info = Path("/proc/meminfo").read_text()
        val = {k: int(v) * 1024 for k, v in re.findall(r"^(\w+):\s+(\d+) kB", info, re.M)}
        return val["MemTotal"] / GB, val.get("MemAvailable", val["MemFree"]) / GB
    except (OSError, KeyError):
        pass
    try:
        import psutil  # type: ignore
        vm = psutil.virtual_memory()
        return vm.total / GB, vm.available / GB
    except ImportError:
        pass
    try:
        from ..llm.embedded import machine_ram_gb
        t = float(machine_ram_gb())
        return t, t * 0.6
    except Exception:  # noqa: BLE001
        return 0.0, 0.0


def _cpu_name() -> str:
    try:
        m = re.search(r"^model name\s*:\s*(.+)$", Path("/proc/cpuinfo").read_text(), re.M)
        if m:
            return m.group(1).strip()
    except OSError:
        pass
    return platform.processor() or platform.machine()


def _gpus() -> list[dict]:
    out: list[dict] = []
    if importlib.util.find_spec("torch") is not None:
        try:
            import torch
            if torch.cuda.is_available():
                for i in range(torch.cuda.device_count()):
                    p = torch.cuda.get_device_properties(i)
                    free = None
                    try:
                        free = torch.cuda.mem_get_info(i)[0] / GB
                    except Exception:  # noqa: BLE001
                        pass
                    out.append({"index": i, "name": p.name, "vram_gb": round(p.total_memory / GB, 1),
                                "vram_free_gb": round(free, 1) if free is not None else None, "kind": "cuda"})
            elif getattr(torch.backends, "mps", None) is not None and torch.backends.mps.is_available():
                out.append({"index": 0, "name": "Apple GPU (MPS, shares RAM)", "vram_gb": None, "kind": "mps"})
        except Exception:  # noqa: BLE001
            pass
    if not out and shutil.which("nvidia-smi"):
        try:
            cp = subprocess.run(["nvidia-smi", "--query-gpu=name,memory.total,memory.free", "--format=csv,noheader,nounits"],
                                capture_output=True, text=True, timeout=10)
            for i, line in enumerate(x for x in cp.stdout.splitlines() if x.strip()):
                name, total, free = [s.strip() for s in line.split(",")[:3]]
                out.append({"index": i, "name": name, "vram_gb": round(float(total) / 1024, 1),
                            "vram_free_gb": round(float(free) / 1024, 1), "kind": "cuda"})
        except (OSError, ValueError, subprocess.SubprocessError):
            pass
    return out


def detect(path: str | os.PathLike = ".") -> dict:
    """What this machine has, measured now."""
    total, avail = _ram()
    du = shutil.disk_usage(path)
    libs = {m: importlib.util.find_spec(m) is not None for m in ("torch", "transformers", "peft", "bitsandbytes", "accelerate")}
    return {"cpu": {"cores": os.cpu_count() or 1, "name": _cpu_name(), "arch": platform.machine()},
            "ram_gb": round(total, 1), "ram_available_gb": round(avail, 1),
            "gpus": _gpus(), "disk_free_gb": round(du.free / GB, 1), "disk_path": str(Path(path).resolve()),
            "os": f"{platform.system()} {platform.release()}", "python": platform.python_version(), "libraries": libs}


def billions(name: str) -> float:
    """Parameters in billions from a model name ("Qwen/Qwen3.5-0.8B" -> 0.8, "Qwen3.6-35B-A3B" -> 35); 0 when unknown."""
    m = re.search(r"(\d+(?:\.\d+)?)\s*[bB](?![a-zA-Z])", str(name).split("/")[-1])
    return float(m.group(1)) if m else 0.0


def memory_needed_gb(params_b: float, method: str, dtype: str = "fp32") -> float:
    """Rough peak memory of a training run in GB (weights + trainable state + activations + runtime overhead)."""
    p = float(params_b)
    if method == "sft":                  # fp32 master weights, gradients and two Adam moments: 16 bytes a parameter
        return 16 * p + 3.0
    if method == "qlora":                # 4-bit weights (about 0.55 bytes a parameter with scales) + LoRA state
        return 0.55 * p + 2.0
    per = 4 if dtype == "fp32" else 2    # lora: frozen weights in fp32 or bf16, tiny trainable part
    return per * p + 2.5


def seconds_per_example(params_b: float, cores: int, tokens: int = 1000, low_memory: bool = False) -> float:
    """CPU estimate from the measured reference run; gradient checkpointing costs about 30% more."""
    s = CPU_SECONDS_PER_EXAMPLE * (params_b / CPU_REF["params_b"]) * (tokens / CPU_REF["tokens"]) * (CPU_REF["cores"] / max(1, cores))
    return round(s * (1.3 if low_memory else 1.0), 2)


def plan_training(params_b: float, hw: dict, budget_minutes: float = 60, tokens_per_example: int = 800,
                  method: str = "auto", disk_needed_gb: float | None = None) -> dict:
    """A training configuration that fits `hw`, or a refusal. method: auto | lora | qlora | sft."""
    p = float(params_b or 0)
    reasons: list[str] = []
    if p <= 0:
        return {"ok": False, "refused": "the model size is unknown, so the memory it needs cannot be checked"}
    libs = hw.get("libraries") or {}
    missing = [m for m in ("torch", "transformers", "peft") if not libs.get(m)]
    disk = disk_needed_gb if disk_needed_gb is not None else round(2.2 * p + 1.0, 1)   # bf16 download + adapter + cache
    if hw.get("disk_free_gb", 0) < disk:
        return {"ok": False, "refused": f"not enough disk: {hw.get('disk_free_gb')} GB free, about {disk} GB needed"}
    cuda = [g for g in hw.get("gpus") or [] if g.get("kind") == "cuda" and g.get("vram_gb")]
    vram = max((g.get("vram_free_gb") or g["vram_gb"] for g in cuda), default=0.0)
    ram = float(hw.get("ram_available_gb") or hw.get("ram_gb") or 0)
    cores = int((hw.get("cpu") or {}).get("cores") or 1)
    base = {"params_b": p, "budget_minutes": budget_minutes, "disk_needed_gb": disk, "paid_cloud": False}

    def fits(need: float, have: float) -> bool:
        return need <= 0.85 * have

    if method in ("sft",):
        need = memory_needed_gb(p, "sft")
        if cuda and fits(need, vram):
            return {**base, "ok": True, "method": "sft", "device": "cuda", "dtype": "bf16", "low_memory": False,
                    "memory_needed_gb": need, "reasons": ["full fine-tuning fits in the GPU memory"], "missing_libraries": missing}
        if not cuda and fits(need, ram) and p <= 0.5:
            return {**base, "ok": True, "method": "sft", "device": "cpu", "dtype": "fp32", "low_memory": False,
                    "memory_needed_gb": need, "reasons": ["full fine-tuning of a very small model fits in RAM"],
                    "missing_libraries": missing}
        return {**base, "ok": False, "refused": f"full fine-tuning needs about {need:.0f} GB "
                f"({'GPU ' + str(vram) + ' GB' if cuda else 'RAM ' + str(round(ram, 1)) + ' GB available'}); "
                "use LoRA, or a bigger machine with the owner's permission"}
    if cuda and method in ("auto", "lora"):
        need = memory_needed_gb(p, "lora", "bf16")
        if fits(need, vram):
            return {**base, "ok": True, "method": "lora", "device": "cuda", "dtype": "bf16", "low_memory": False, "rank": 16,
                    "memory_needed_gb": need, "reasons": [f"LoRA in bf16 fits the GPU ({vram} GB)"], "missing_libraries": missing}
        reasons.append(f"LoRA in bf16 needs about {need:.1f} GB, the GPU has {vram} GB")
    if cuda and method in ("auto", "qlora"):
        need = memory_needed_gb(p, "qlora")
        if not libs.get("bitsandbytes"):
            reasons.append("QLoRA needs the bitsandbytes library, which is not installed")
        elif fits(need, vram):
            return {**base, "ok": True, "method": "qlora", "device": "cuda", "dtype": "nf4", "low_memory": True, "rank": 16,
                    "memory_needed_gb": need, "reasons": reasons + [f"QLoRA (4-bit) fits the GPU ({vram} GB)"],
                    "missing_libraries": missing}
        else:
            reasons.append(f"QLoRA needs about {need:.1f} GB, the GPU has {vram} GB")
        if method == "qlora":
            return {**base, "ok": False, "refused": "; ".join(reasons)}
    if method == "qlora":
        return {**base, "ok": False, "refused": "QLoRA needs a CUDA GPU; this machine has none"}
    # CPU (or a GPU that is too small): LoRA in RAM
    for dtype, low in (("fp32", False), ("bf16", True)):
        need = memory_needed_gb(p, "lora", dtype)
        if fits(need, ram):
            spe = seconds_per_example(p, cores, tokens_per_example, low)
            n = int(budget_minutes * 60 / spe) if spe else 0
            if n < MIN_EXAMPLES:
                return {**base, "ok": False, "refused": f"too slow here: about {spe:.0f} s an example on {cores} CPU cores, "
                        f"only {n} examples in {budget_minutes:.0f} minutes (at least {MIN_EXAMPLES} needed); "
                        "a GPU machine would need the owner's permission"}
            return {**base, "ok": True, "method": "lora", "device": "cpu", "dtype": dtype, "low_memory": low, "rank": 16,
                    "memory_needed_gb": need, "seconds_per_example": spe, "examples_in_budget": n,
                    "reasons": reasons + [f"LoRA in {dtype} fits {round(ram, 1)} GB of available RAM"
                                          + (" with gradient checkpointing" if low else "")],
                    "missing_libraries": missing}
        reasons.append(f"LoRA in {dtype} needs about {need:.1f} GB, {round(ram, 1)} GB RAM available")
    return {**base, "ok": False, "refused": "; ".join(reasons) + ". A bigger machine would need the owner's permission"}


if __name__ == "__main__":
    print(json.dumps(detect(), indent=1))
