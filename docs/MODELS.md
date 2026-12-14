# النماذج في WONBA

الموقع يستخدم مستويات خادم WONBA الخمسة (ماكس، قوي، متوسط، خفيف، سريع). على جهازك تختار أنت المصدر: نموذج محلي، أو النموذج المدمج، أو مفتاحك لمزوّد. لا يُستخدم مزوّد لم تختره، ولا يُنتقل إلى نموذج مدفوع من تلقاء نفسه.

## نموذج محلي
```bash
# Ollama
ollama pull qwen2.5:7b
python -m wonba config set llm.model qwen2.5:7b
# أو llama.cpp
llama-server -m model.gguf --jinja --port 8080
python -m wonba config set llm.base_url http://127.0.0.1:8080/v1
```
أو `python -m wonba models setup`: يثبّت Ollama عبر winget بعد موافقتك، ويحمّل نموذجاً يناسب ذاكرة جهازك.

بدون أي نموذج تبقى الأوامر المباشرة متاحة: `/run` و`/open` و`/ls` و`/site` و`/undo` و`/help`.

## النموذج المدمج
النموذج هنا **ملفات داخل مجلد البيانات** (`<data_dir>/models/`) تعمل بلا تطبيق خارجي ولا مفتاح API ولا تكلفة رموز: محرك `llama-server` من llama.cpp (ترخيص MIT) مع ملف أوزان GGUF. يبدأ المحرك عند أول استخدام على `127.0.0.1` فقط، ويُعاد تشغيله إن تعطل، ويتوقف عند إغلاق التطبيق، ولا تخرج أي بيانات من الجهاز. عند اكتمال المحرك والأوزان يُسجَّل تلقائياً مزوّد «مدمج» ويصبح الافتراضي ما لم تكن اخترت غيره.
```
wonba models embedded install [--tier strong|medium|light] [--gpu vulkan] [--binary مسار_llama-server]
wonba models import ملف.gguf [--tier medium]      # بدون إنترنت: نسخ ملف من USB/الحزمة
wonba models embedded status | start | stop
```
- المستويات (Apache-2.0، أقوى نماذج مفتوحة تعمل على كمبيوتر عادي، تُحقق منها على Hugging Face في ديسمبر 2026): قوي = Qwen3.6-35B-A3B (‏22.1 GB، لأجهزة 32 GB رام؛ MoE بثلاثة مليارات نشطة فيسرع حتى على المعالج)، متوسط = Qwen3.5-9B (‏5.7 GB، لـ16 GB)، خفيف = Qwen3.5-4B (‏2.74 GB)؛ يُختار المستوى تلقائياً حسب ذاكرة الجهاز. تنزيل المحرك والأوزان يمر بنظام الموافقات (تنزيل + تثبيت)، ويُستأنف عند الانقطاع، ويُتحقق من الحجم وsha256 (من Hugging Face عبر `X-Linked-Etag` ومن بصمة إصدار GitHub) وترويسة GGUF.
- **المنصة:** من لوحة المالك ← النماذج ← «النموذج المدمج» (أو `wonba models embedded install --platform --yes` ثم زر «اعتماد»)، فتُخدَّم مستويات قوي/متوسط/خفيف من خادم المنصة نفسه. العملاء يرون أسماء المستويات فقط لا أسماء الملفات.
- لشحن الأوزان مع الحزمة: ضع ملف `.gguf` في `<data_dir>/models/weights/` فيُكتشف تلقائياً.

## ربط مفاتيحك (خطوة واحدة)
```
wonba models connect        # يطلب مفتاح OrcaRouter ثم مفتاح جوجل (لا يظهران على الشاشة)
```
- قوي: **Kimi K3.1 Pro** (أقوى نموذج مفتوح الأوزان حالياً) عبر OrcaRouter، واحتياطه DeepSeek بنفس المفتاح.
- متوسط وخفيف: Gemini Flash وFlash-Lite عبر واجهة جوجل الأصلية (تقبل مفاتيح AI Studio الجديدة `AQ.` والقديمة `AIza`)، ويختار تلقائياً أحدث إصدار إن أوقفت جوجل نموذجاً.
- المفاتيح تُحفظ في ملف أسرار محلي بصلاحيات المالك فقط، لا في الإعدادات ولا في الكود. تحقق: `wonba models ping orca-strong`.
- أو بلا مفاتيح على الجهاز إطلاقاً: `wonba models add site --kind wonba-cloud --base-url https://wonba-api.<حسابك>.workers.dev/api/chat --model wonba-medium` فيستخدم البرنامج مستويات خادمك على Cloudflare (المفاتيح على الخادم).

## العمل بدون إنترنت
راجع [OFFLINE.md](OFFLINE.md).
