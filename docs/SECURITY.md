# الأمان في WONBA

## الموافقات (core/approval.py + core/risk.py)
كل أمر أو إجراء يُحلَّل إلى فئات خطر قبل التنفيذ، ثم تُطبَّق السياسة:

| الفئة | الافتراضي | قابل للتخفيف؟ |
|---|---|---|
| read, write (داخل مجلد العمل) | تلقائي | — |
| execute, install_project, network, ui_control, process_control, write_outside | اسأل (يمكن منح «لبقية المهمة») | نعم |
| delete, install, download, network_send, publish, system_change, service_control, privileged, persistence, destructive, obfuscated | **موافقة منفصلة لكل إجراء** | لا — تُفرض في `clamp_policy` |
| credential (كلمات المرور ومخازن الاعتماد)، wonba_state (سجل WONBA وإعداداته) | **ممنوع دائماً** | لا |
| security_tamper (تعطيل مكافح الفيروسات/الجدار الناري) | ممنوع (أو موافقة دائمة) | لا يصبح تلقائياً |

- بطاقة الموافقة تعرض **الأمر الحرفي** وأسباب الخطر قبل التنفيذ.
- تحليل PowerShell/CMD/bash يفك التمويه (backtick, ^) ويفك `-EncodedCommand` ويحلل الأوامر المتداخلة (`powershell -Command`).
- المحلل دفاع إضافي وليس ضماناً: أي أمر غير معروف يُصنَّف `execute` ويحتاج موافقة.

## حماية الأسرار
- منع قراءة مخازن الاعتماد: مفاتيح SSH الخاصة، `.aws/credentials`، ملفات كلمات مرور المتصفحات، `Microsoft\Credentials|Protect|Vault`، SAM، `.kdbx`…
- حجب الأسرار (مفاتيح API، رموز GitHub، JWT، `password=`) من مخرجات الأدوات قبل وصولها للنموذج أو السجل أو الواجهة.
- لا تُرسل ملفات المستخدم للإنترنت إلا بموافقة صريحة (`network_send`/`publish`)، ووضع «بدون إنترنت» يمنع كل الشبكة.

## السجل والتراجع والإيقاف
- سجل تدقيق JSONL بسلسلة SHA-256 (`wonba audit verify` يكشف أي تعديل أو حذف).
- كل كتابة/حذف/نقل يُسجَّل مع طريقة عكسه؛ الحذف يذهب إلى «سلة» WONBA؛ التراجع يرفض الكتابة فوق تعديلات المستخدم اللاحقة إلا بالفرض.
- الإيقاف الطارئ: زر الواجهة، `Ctrl+C`، اختصار عام على Windows (`ctrl+alt+shift+x`)، وزاوية الشاشة (pyautogui fail-safe). الإيقاف يقتل شجرة العمليات الجارية ويلغي الموافقات المعلّقة.

## الواجهة المحلية
- تستمع على `127.0.0.1` فقط، برمز عشوائي لكل تشغيل، مع فحص `Host` (ضد DNS rebinding) و`Origin` لطلبات POST، وسياسة CSP تمنع أي سكربت خارجي، و`no-referrer`.
- لا مكتبات من CDN: xterm.js مضمّن.

## الصلاحيات والعزل
- يرفض WONBA العمل بصلاحيات المدير افتراضياً (`--allow-admin` للاستثناء الصريح). المثبّت يعمل بصلاحيات المستخدم (`PrivilegesRequired=lowest`).
- مجلد عمل معزول للمشاريع؛ الكتابة خارجه تحتاج موافقة، ومجلدات النظام تُصنَّف `privileged`.
- العزل التنفيذي في `exec/sandbox.py`: تنظيف متغيرات البيئة من الأسرار، حدود الموارد (rlimits على POSIX، Job Objects على Windows)، وخيار Windows Sandbox للبرامج غير الموثوقة.
