# WONBA

مساعد بالعربي يبني المواقع والتطبيقات ويفحصها في متصفح حقيقي قبل أن يسلّمها، وينفّذ المهام على جهازك بعد موافقتك.

An Arabic-first assistant that builds websites and full-stack apps, checks them in a real browser before handing them over, and runs tasks on your computer with your approval.

- **الموقع:** https://s11901963-spec.github.io/wonba/ (التطبيق نفسه في `app.html`)
- **التحميل:** [صفحة الإصدارات](https://github.com/s11901963-spec/wonba/releases/latest)

## ما الذي يعمل اليوم

- **الاستوديو في المتصفح.** تكتب طلبك بجملة، فيكتب الصفحات، وفي التطبيقات الكاملة يكتب معها الخادم وقاعدة البيانات والحسابات والصلاحيات. يشغّل كل صفحة في المعاينة ويفحصها: الأخطاء، والأزرار، والروابط، وعرض الجوال، ومسارات الخادم بحساب حقيقي، ثم يصلح ما يجده. التطبيق الكامل يُصدَّر ملف ZIP يعمل بأمر واحد على Node (`node server.js`).
- **المحادثة.** خمسة مستويات للنموذج من خادم WONBA، من «ماكس» للمهام الصعبة إلى «سريع» للردود القصيرة. تبني المواقع والملفات، وتملأ قوالبك (PDF أو Word أو HTML) وتخرجها PDF، وتُحفظ المحادثات في متصفحك.
- **تطبيق سطح المكتب لويندوز ولينكس.** يشغّل المحرك على جهازك: يكتب الملفات، ويشغّل الأوامر في طرفية حقيقية، ويتحكم بالشاشة والبرامج. الإجراءات الحساسة تنتظر موافقتك، وكل إجراء في سجل تدقيق مربوط بالبصمات (SHA-256) فلا يُعدَّل دون أن يظهر ذلك، والتغييرات قابلة للتراجع، وزر الإيقاف الطارئ ظاهر دائماً. يعمل بدون إنترنت مع نموذج محلي.
- **الربط بين الموقع وجهازك.** زر «ربط بجهازي» في الموقع يرسل المهام إلى المحرك على جهازك بعد موافقتك داخل التطبيق.
- **التحسن اليومي.** كل يوم يبني الاستوديو ستة مواقع ثابتة ويفحصها، ويكتب لنفسه دروساً من أخطائه، ولا يعتمد درساً جديداً إلا إذا ارتفعت الدرجة. النتائج في «سجل التطور» داخل الموقع.
- **تجريبي:** تطبيق أندرويد (APK) وإضافة لمتصفح Chrome وEdge تقرأ الصفحة وتضغط وتكتب بإذنك.

## حدود معروفة

- الدفع في التطبيقات التي يبنيها الاستوديو غير موصول بعد: الطلب يُحفظ بحالة «بانتظار الدفع» والصفحة تقول ذلك، ولا يُحاكى أي دفع.
- النشر برابط من الاستوديو للمواقع الثابتة فقط. التطبيق الكامل (بخادم وقاعدة بيانات) يُصدَّر ZIP ويُشغَّل على Node أو على أي خادم.
- البرنامج غير موقّع رقمياً بعد، فقد يظهر تنبيه Windows SmartScreen عند أول تشغيل.
- التحكم بالشاشة والنماذج المحلية تحتاج تطبيق سطح المكتب، ولا تعمل من الموقع وحده.
- تطبيق أندرويد وإضافة المتصفح لم يُختبرا بعد على أجهزة كثيرة.

حالة كل وظيفة ونتائج الاختبارات: [IMPLEMENTATION_STATUS.md](IMPLEMENTATION_STATUS.md) و[KNOWN_ISSUES.md](KNOWN_ISSUES.md).

## التشغيل

### من الإصدارات
- **ويندوز 10 و11:** `WONBA-Windows-x64-Setup.exe` يُثبَّت لحسابك بدون صلاحيات مدير، أو `WONBA-Windows-x64.msi`، أو `WONBA-Windows-x64.zip` نسخة محمولة.
- **لينكس x86_64:** `WONBA-Linux-x86_64.AppImage` لأي توزيعة، أو `WONBA-Linux-amd64.deb` لـ Ubuntu وDebian، أو `.tar.gz`.

كل إصدار يُبنى على ويندوز ولينكس ([release.yml](.github/workflows/release.yml))، وتمر عليه الاختبارات، ويُشغَّل كل ملف ويُتحقق أن واجهته تستجيب قبل النشر. بصمات SHA-256 مكتوبة في ملاحظات الإصدار وتحت كل زر في صفحة التحميل.

### من الكود
ويندوز:
```powershell
python -m pip install -r requirements-windows.txt
python -m wonba doctor          # فحص البيئة
python -m wonba serve           # يفتح الواجهة في نافذة Edge
```
لينكس وmacOS:
```bash
python3 -m pip install -r requirements.txt
./scripts/run.sh                # = python3 -m wonba serve
```
البناء محلياً: `pyinstaller packaging/wonba.spec` ثم `bash packaging/linux/build.sh`، أو `packaging\build_windows.ps1` على ويندوز.

iPadOS: راجع [docs/IPADOS.md](docs/IPADOS.md) (يعمل داخل a-Shell مع نموذج محلي).

### المنصة متعددة المستخدمين
حسابات واشتراكات ولوحة للمالك وأجهزة مربوطة:
```bash
python -m wonba saas init-owner                              # بريد المالك وكلمة مروره
python -m wonba saas serve --host 0.0.0.0 --port 8800 --base-url https://نطاقك
```
ربط جهاز ويندوز بحسابك لينفّذ المهام المرسلة من الموقع:
```bash
python -m wonba device pair --server https://نطاقك --code <الرمز>
python -m wonba device run
```

## النماذج
تختار أنت مصدر النموذج: نموذج محلي (Ollama أو llama.cpp)، أو النموذج المدمج (ملفات GGUF داخل مجلد البيانات بلا تطبيق خارجي ولا مفتاح)، أو مفتاحك لمزوّد. لا يُستخدم مزوّد لم تختره، ولا يُنتقل إلى نموذج مدفوع من تلقاء نفسه. المفاتيح تُحفظ على جهازك فقط، لا في الإعدادات ولا في الكود.

التفاصيل والأوامر: [docs/MODELS.md](docs/MODELS.md). العمل بدون إنترنت: [docs/OFFLINE.md](docs/OFFLINE.md).

## أوامر سطر الأوامر
| الأمر | ما يفعله |
|---|---|
| `wonba serve` | الواجهة المحلية: المحادثة، والطرفية الحية، والملفات، والسجل، والمهارات، والتراجع، والإعدادات |
| `wonba chat` / `wonba run "مهمة"` | محادثة، أو مهمة واحدة، مع الموافقات في الطرفية |
| `wonba do /run dir` | أمر مباشر بلا نموذج |
| `wonba term "npm test"` | تشغيل أمر حقيقي ومشاهدة مخرجاته لحظة بلحظة |
| `wonba site اسم "وصف"` | بناء موقع وتشغيله واختباره في متصفح حقيقي |
| `wonba models ...` | المزوّدون: محلي، ومدمج، ومفاتيحك، والمستويات |
| `wonba skills ...` | المهارات: تعليمات يتبعها النموذج في مجال معيّن |
| `wonba github search/clone` | البحث عن المستودعات واستنساخها |
| `wonba tools detect/install` | اكتشاف أدوات التطوير وتثبيتها بموافقتك |
| `wonba twin inventory/snapshot/diff/impact/health` | صورة كاملة عن الجهاز ومقارنتها بين وقتين |
| `wonba audit verify` / `wonba undo list` | التحقق من سلامة السجل، والتراجع |
| `wonba offline on` | منع كل أدوات الشبكة |

## الاختبارات
```bash
./scripts/test.sh      # compileall وكل الاختبارات (scripts\test.ps1 على ويندوز)
./scripts/bench.sh     # قياسات فعلية في bench_results/latest.json
```

## التوثيق
[المعمارية](docs/ARCHITECTURE.md) · [الأمان](docs/SECURITY.md) · [النماذج](docs/MODELS.md) · [بدون إنترنت](docs/OFFLINE.md) · [مختبر التحسين](docs/EVOLUTION.md) · [محرك المشاريع](docs/PROJECT_ENGINE.md) · [المهارات](docs/SKILLS_ENGINE.md) · [عقود الوحدات](docs/CONTRACTS.md) · [iPadOS](docs/IPADOS.md) · [المكتبات والتراخيص](docs/THIRD_PARTY.md)

المكتبات المضمّنة وتراخيصها في [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). تصميم الموقع يتبع دليل [unslop](https://github.com/heydamir/unslop) من Damir Sokolovsky (CC BY 4.0)، والأيقونات من [Lucide](https://lucide.dev) (ISC).
