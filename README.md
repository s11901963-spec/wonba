# WONBA

## التحميل
- **ويندوز 10/11:** ‏`WONBA-Windows-x64-Setup.exe` (مثبّت لحسابك، بدون صلاحيات مدير) أو `WONBA-Windows-x64.zip` (محمولة).
- **لينكس x86_64:** ‏`WONBA-Linux-x86_64.AppImage` (أي توزيعة) أو `WONBA-Linux-amd64.deb` (Ubuntu/Debian) أو `.tar.gz`.

كل الملفات في [صفحة الإصدارات](https://github.com/s11901963-spec/wonba/releases/latest). تُبنى تلقائياً على أجهزة ويندوز ولينكس حقيقية (`.github/workflows/release.yml`)، ويُشغَّل كل ملف ويُتحقق أن واجهته تستجيب قبل النشر. البناء محلياً: `pyinstaller packaging/wonba.spec` ثم `bash packaging/linux/build.sh`.


محرك ذكاء اصطناعي **محلي** ينفّذ المهام فعلياً على الكمبيوتر: يكتب الملفات، يشغّل الأوامر في طرفية حقيقية، يبني المشاريع ويختبرها، ويتحكم بالبرامج — مع **موافقة بشرية** على الإجراءات الحساسة، **سجل تدقيق** مقاوم للتلاعب، **تراجع** عن التغييرات، و**زر إيقاف طارئ**.

- يعمل بدون إنترنت مع نموذج محلي (Ollama أو llama.cpp أو تطبيق OnDevice LLM على الآيباد) — راجع [docs/OFFLINE.md](docs/OFFLINE.md).
- كل ما يظهر في الطرفية هو مخرجات حقيقية لعملية حقيقية؛ لا محاكاة.
- حالة كل وظيفة (مكتمل/جزئي/مخطط) ونتائج الاختبارات الفعلية: [docs/STATUS.md](docs/STATUS.md).

## التشغيل السريع

### Windows 10/11
```powershell
python -m pip install -r requirements-windows.txt
python -m wonba doctor          # فحص البيئة
python -m wonba serve           # يفتح الواجهة في نافذة Edge
```
أو ثبّت حزمة `WONBA-Setup.exe` (تثبيت للمستخدم الحالي بلا صلاحيات مدير) الناتجة عن `packaging\build_windows.ps1`.

### Linux / macOS
```bash
python3 -m pip install -r requirements.txt
./scripts/run.sh                # = python3 -m wonba serve
```

### iPadOS
راجع [docs/IPADOS.md](docs/IPADOS.md) (يعمل داخل a-Shell مع نموذج محلي من تطبيق OnDevice LLM).

## النموذج المحلي
```bash
# Ollama (الافتراضي)
ollama pull qwen2.5:7b
python -m wonba config set llm.model qwen2.5:7b
# أو llama.cpp
llama-server -m model.gguf --jinja --port 8080
python -m wonba config set llm.base_url http://127.0.0.1:8080/v1
```
بدون أي نموذج تبقى **الأوامر المباشرة** متاحة: `/run`, `/open`, `/ls`, `/site`, `/undo`, `/help`.

## النموذج المدمج داخل المشروع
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

## التشغيل المستقل (بدون أي خدمة خارجية إلزامية)
1. **المحرك على جهازك:** `python -m wonba serve`
2. **نموذج محلي مجاني:** `python -m wonba models setup` يثبّت Ollama عبر winget بعد موافقتك، ويحمّل نموذجاً مناسباً لذاكرة جهازك. أو أضف مفتاحك الخاص من صفحة النماذج.
3. **المنصة متعددة المستخدمين** (حسابات، اشتراكات، لوحة المالك، أجهزة):
   ```bash
   python -m wonba saas init-owner                              # بريد وكلمة مرور المالك
   python -m wonba saas serve --host 0.0.0.0 --port 8800 --base-url https://نطاقك
   ```
   من لوحة المالك ← النماذج اربط نموذجاً (Ollama على الخادم نفسه، أو مفتاحك). ومن ← 🎨 المظهر غيّر شكل المنصة بطلب نصي.
4. **ربط جهاز Windows بحسابك:**
   ```bash
   python -m wonba device pair --server https://نطاقك --code <الرمز>
   python -m wonba device run
   ```
حالة كل متطلب والأدلة: [FINAL_IMPLEMENTATION_REPORT.md](FINAL_IMPLEMENTATION_REPORT.md).

## أوامر سطر الأوامر
| الأمر | الوظيفة |
|---|---|
| `wonba serve` | الواجهة المحلية (محادثة، طرفية حية، ملفات، متابعة، سجل، مهارات، تراجع، إعدادات) |
| `wonba chat` / `wonba run "مهمة"` | محادثة أو مهمة واحدة مع موافقات في الطرفية |
| `wonba do /run dir` | أمر مباشر بلا نموذج |
| `wonba term "npm test"` | تشغيل أمر حقيقي ومشاهدة مخرجاته لحظياً |
| `wonba site اسم "وصف"` | بناء موقع وتشغيله واختباره في متصفح حقيقي |
| `wonba github search/clone` | البحث عن المستودعات واستنساخها |
| `wonba tools detect/install` | اكتشاف الأدوات وتثبيتها (بموافقة) |
| `wonba twin inventory/snapshot/diff/impact/health` | التوأم الرقمي للجهاز |
| `wonba audit verify` / `wonba undo list` | التحقق من السجل / التراجع |
| `wonba offline on` | وضع بدون إنترنت |

## الاختبارات والقياسات
```bash
./scripts/test.sh      # compileall + كل الاختبارات (scripts\test.ps1 على Windows)
./scripts/bench.sh     # قياسات فعلية -> bench_results/latest.json
```

## التوثيق
[مختبر التطور EVOLUTION Ω](docs/EVOLUTION.md) · [المعمارية](docs/ARCHITECTURE.md) · [الأمان](docs/SECURITY.md) · [المستودعات والتراخيص](docs/THIRD_PARTY.md) · [iPadOS](docs/IPADOS.md) · [بدون إنترنت](docs/OFFLINE.md) · [عقود الوحدات](docs/CONTRACTS.md)
