// A light bridge from the owner-only models-lab page to the real GPU-training engine, which needs a rented GPU and
// a writable disk — things this Worker cannot do (see docs/systems/gpu-training-bridge.md). requestGpuTraining()
// only hands the request to GitHub Actions (repository_dispatch, event_type "gpu-train", handled by
// .github/workflows/gpu-train.yml) and answers at once with a request id; the real work (dataset build, a rented
// GPU pod, real LoRA training, evaluation, registry update) happens there and takes many minutes, not seconds.
// This file never stores or returns the GH_DISPATCH_TOKEN secret, and never sees RUNPOD_API_KEY at all (that
// secret belongs to the GitHub Actions workflow only, never to this Worker).
import type { Env } from "./index";

export const GPU_TRAIN_REPO = "s11901963-spec/wonba";    // this repository (owner/name); not a secret
const DISPATCH_EVENT = "gpu-train";
const MODEL_RX = /^[A-Za-z0-9_.\-/]{1,120}$/;
const TASK_RX = /^[A-Za-z0-9_.\- ]{1,60}$/;

function randomId(): string {
  const b = crypto.getRandomValues(new Uint8Array(9));
  let s = "";
  for (const x of b) s += x.toString(36).padStart(2, "0");
  return "gpu-" + s.slice(0, 16);
}

interface GpuTrainRequest { model?: unknown; task?: unknown; budget_minutes?: unknown; dry_run?: unknown; confirm_cost?: unknown; gpu_type?: unknown }

export async function requestGpuTraining(raw: unknown, env: Env, fetchImpl: typeof fetch = fetch): Promise<{ status: number; body: unknown }> {
  const b = (raw && typeof raw === "object" ? raw : {}) as GpuTrainRequest;
  const model = String(b.model ?? "").trim();
  const task = String(b.task ?? "tool-choice").trim() || "tool-choice";
  const budgetMinutes = Number(b.budget_minutes ?? 60);
  const dryRun = b.dry_run !== false;   // default to a dry run: a real paid run needs an explicit "dry_run": false
  const confirmCost = b.confirm_cost === true;
  const gpuType = String(b.gpu_type ?? "RTX A4000").trim();

  if (!model || !MODEL_RX.test(model)) return { status: 400, body: { error: { message: "اكتب معرّف نموذج صالح على Hugging Face (مثل Qwen/Qwen2.5-7B-Instruct)." } } };
  if (!TASK_RX.test(task)) return { status: 400, body: { error: { message: "اسم المهمة غير صالح." } } };
  if (!Number.isFinite(budgetMinutes) || budgetMinutes < 5 || budgetMinutes > 240) {
    return { status: 400, body: { error: { message: "حدّ الدقائق يجب أن يكون بين 5 و 240." } } };
  }
  const token = env.GH_DISPATCH_TOKEN;
  if (!token) {
    return { status: 503, body: { error: { message: "تدريب المعالجات السحابية غير مفعّل على الخادم بعد: على صاحب المشروع إضافة GH_DISPATCH_TOKEN كسر (secret) على Cloudflare Workers أولاً (موجود أصلاً لجسر المهارات)، وإضافة RUNPOD_API_KEY كسر على GitHub Actions (ليس على Cloudflare) قبل أي تشغيل حقيقي." } } };
  }
  const id = randomId();
  let r: Response;
  try {
    r = await fetchImpl(`https://api.github.com/repos/${GPU_TRAIN_REPO}/dispatches`, {
      method: "POST",
      headers: { Authorization: `Bearer ${token}`, Accept: "application/vnd.github+json", "Content-Type": "application/json", "User-Agent": "wonba-gpu-train-bridge" },
      body: JSON.stringify({
        event_type: DISPATCH_EVENT,
        client_payload: { request_id: id, model, task, budget_minutes: budgetMinutes, dry_run: dryRun, confirm_cost: confirmCost, gpu_type: gpuType },
      }),
    });
  } catch {
    return { status: 502, body: { error: { message: "تعذّر الوصول إلى GitHub Actions." } } };
  }
  if (!r.ok) {
    const detail = (await r.text().catch(() => "")).slice(0, 300);
    return { status: 502, body: { error: { message: "رفض GitHub Actions تشغيل محرك التدريب على المعالجات السحابية.", status: r.status, detail } } };
  }
  return {
    status: 200,
    body: {
      ok: true, request_id: id, status: "queued", dry_run: dryRun,
      note: dryRun
        ? "هذا تقدير تكلفة فقط (لا يُنشئ أي معالج رسومي ولا ينفق أي مال). تابع النتيجة من سجلّ GitHub Actions (gpu-train.yml) بعنوان الطلب " + id + "."
        : "بدأ تشغيل حقيقي سيستأجر معالج رسومي سحابياً وينفق مالاً حقيقياً على حساب RunPod الخاص بصاحب المشروع. يستغرق عادة عشرات الدقائق. تابع النتيجة من سجلّ GitHub Actions (gpu-train.yml) وسجلّ النماذج models-lab بعنوان الطلب " + id + ".",
    },
  };
}
