# WONBA على iPadOS

**الحالة:** مكتوب ومختبَر على Linux بنفس مسار التنفيذ المستخدم على الآيباد، لكنه **لم يُشغَّل على جهاز iPad حقيقي** بعد.

## الفكرة
iPadOS يمنع التطبيقات من تشغيل برامج خارجية حقيقية (لا PowerShell ولا Node.js أصلي) ولا يسمح بـ pip إلا لحزم Python الخالصة. لذلك:

| الجزء | الحل على الآيباد |
|---|---|
| محرك التنفيذ | نواة WONBA (مكتبة Python القياسية فقط) داخل تطبيق **a-Shell** |
| الطرفية | أوامر a-Shell الحقيقية عبر `subprocess` (ios_system)، أو تنفيذ Python داخل العملية مع إيقاف تعاوني |
| Git | أداة git المتوفرة في a-Shell إن وُجدت، أو `dulwich` (Python خالص) |
| النموذج المحلي | تطبيق **OnDevice LLM** (مستودع local-llm-ios): واجهة متوافقة مع OpenAI على `http://127.0.0.1:11434/v1` مع مفتاح API |
| الواجهة | نفس واجهة WONBA في Safari (أو المتصفح الداخلي) على `127.0.0.1` |
| الحفظ والاستكمال | SQLite في `~/Documents/WONBA/.wonba` — المهام والذاكرة تبقى بعد إغلاق التطبيق |

## الإعداد
1. ثبّت **a-Shell** و**OnDevice LLM** من App Store. نزّل نموذجاً داخل OnDevice LLM، وفعّل الواجهة المحلية فيه، وانسخ مفتاح API.
2. انقل مجلد WONBA إلى `~/Documents/WONBA-src` في a-Shell (عبر تطبيق الملفات أو بالأمر `git clone`).
3. في a-Shell:
   ```sh
   cd ~/Documents/WONBA-src
   pip install dulwich            # اختياري: Git بلغة Python الخالصة
   python3 -m wonba config set llm.base_url http://127.0.0.1:11434/v1
   python3 -m wonba config set llm.api_key "المفتاح-من-OnDevice"
   python3 -m wonba config set llm.model "اسم-النموذج"
   python3 -m wonba serve --no-browser      # يستخدم المنفذ 8777 تلقائياً على iOS
   ```
4. افتح الرابط المطبوع (يتضمن رمز الدخول) في Safari.

## مهم: التطبيقات الثلاثة يجب أن تبقى نشطة
iPadOS يعلّق التطبيقات في الخلفية، و**مستمع OnDevice LLM يتوقف عندما ينتقل التطبيق للخلفية**. استخدم **Split View** أو **Stage Manager** لإبقاء a-Shell وSafari (وOnDevice LLM عند التفكير) ظاهرة.
المنفذ 8765 محجوز لخادم relay في a-Shell، لذلك يستخدم WONBA المنفذ 8777 على iOS.

## ما لا يعمل على الآيباد
- التحكم بسطح المكتب (الفأرة، UI Automation، لقطات الشاشة لتطبيقات أخرى) — ممنوع في iPadOS.
- تثبيت البرامج (winget وأمثاله)، وحزم pip التي تحتوي على كود C، وNode.js الأصلي (قد تتوفر أوامر إضافية في بعض إصدارات a-Shell ويكتشفها `tool_check`).
- المهام الطويلة تتوقف إذا أُغلقت الشاشة أو انتقل a-Shell للخلفية.

## الطريق إلى تطبيق أصلي
تطبيق مستقل يحتاج Mac مع Xcode وحساب مطوّر Apple: SwiftUI + WKWebView لنفس الواجهة، وCPython المدمج (Python-Apple-support من BeeWare) لتشغيل نواة WONBA داخل التطبيق، وllama.cpp (XCFramework عبر `build-xcframework.sh`) أو MLX للنموذج. هذا **مخطط وغير منفّذ**، ومراجعة App Store تقيّد تنزيل كود قابل للتنفيذ (البند 2.5.2).
