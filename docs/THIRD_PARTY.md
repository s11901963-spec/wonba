# المستودعات المرجعية وتراخيصها

لم تُنسخ أكواد هذه المستودعات داخل WONBA. قائمة الآلة في `third_party/repos.json`، والجلب عند الحاجة:
`scripts/fetch_third_party.sh` أو `scripts\fetch_third_party.ps1` (يحتاج إنترنت).

| المستودع | الرخصة | القرار | الدور |
|---|---|---|---|
| llama.cpp | MIT | مستخدم (محرك) | خادم llama-server المتوافق مع OpenAI |
| Ollama | MIT | مستخدم (محرك) | المحرك الافتراضي على Windows |
| pyautogui | BSD-3 | اعتمادية | الفأرة ولوحة المفاتيح وزاوية الأمان |
| pywinauto | BSD-3 | اعتمادية | UI Automation على Windows |
| local-llm-ios (OnDevice LLM) | MIT | مستخدم على الآيباد | نموذج على الجهاز بواجهة OpenAI على المنفذ 11434 |
| openpyxl | MIT | اعتمادية | ملفات Excel |
| Open Interpreter | Apache-2.0 | مرجع تصميم | نسخة من Codex بلغة Rust: أفكار سياسة الأوامر والعزل |
| aider | Apache-2.0 | مرجع تصميم | تعديلات SEARCH/REPLACE وحلقة اختبار ← إصلاح |
| OpenHands (Agent Canvas) | MIT | مرجع تصميم | لوحة تحكم لوكلاء البرمجة |
| bolt.diy | MIT | مرجع تصميم | يعتمد على WebContainers ذات القيود التجارية — لم يُعتمد |
| dyad | Apache-2.0 (عدا `src/pro`) | مرجع تصميم | لا يُستخدم أي شيء من `src/pro` |
| GrapesJS | BSD-3 | مرشح | المحرر المرئي المفضل (مستقل عن الإطار، يعمل بلا إنترنت) |
| Puck | MIT | مرشح | محرر مرئي لـ React |
| Onlook | Apache-2.0 | مرشح | محرر مرئي لـ Next.js |
| FlaUI | MIT | غير مدمج | يكرر pywinauto ويحتاج جسر ‎.NET |
| LangGraph | MIT | غير مدمج | منسّق WONBA أبسط وبلا اعتماديات |
| Microsoft Agent Framework | MIT | غير مدمج | يتداخل مع المنسّق |
| exceljs | MIT | غير مدمج | يكرر openpyxl |
| Univer | Apache-2.0 | غير مدمج | غير مطلوب حالياً |

مكوّنات مضمّنة في الواجهة: `@xterm/xterm` 6.0.0 و`@xterm/addon-fit` 0.11.0 (MIT) — نصوص الرخصة في `wonba/ui/static/vendor/`.

ملاحظة: Apache-2.0 تتطلب ذكر المصدر وملف NOTICE إن نُسخ كود منها مستقبلاً؛ الاستخدام الحالي أفكار تصميم فقط.

## إضافات 2026-12-06
- anthropics/skills — Apache-2.0 — مهارتا `frontend-design` و`webapp-testing` منسوختان كما هما في `wonba/skills/builtin/` (commit c82f95bc9d46) مع `LICENSE.txt` و`NOTICE.md`؛ أُضيف `skill.json` فقط.
- python-docx (MIT) وpython-pptx (MIT) — مكتبات اختيارية لمحرك المستندات.
- تفاصيل التقييم والقرارات: `docs/REPO_EVALUATION.md`.
- ggml-org/llama.cpp — MIT — محرك `llama-server` يُنزَّل جاهزاً من إصداراته الرسمية وقت التثبيت (لا يُنسخ كوده إلى المستودع).
- Qwen3.6-35B-A3B / Qwen3.5-9B / Qwen3.5-4B (GGUF من مستودعات unsloth على Hugging Face، الأصل Qwen) — Apache-2.0 — أوزان تُنزَّل بموافقة المستخدم ولا تُضمَّن في المستودع.
