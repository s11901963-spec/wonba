# تقييم المستودعات المفتوحة (2026-12-06)

طريقة الفحص: استنساخ سطحي حقيقي من GitHub، قراءة ملف الترخيص وتاريخ آخر commit وملف الاعتماديات، ثم قرار. لا تكرار لما هو موجود (OpenHands وaider وbolt.diy وdyad وpuck وonlook وgrapesjs وuniver وopenpyxl وexceljs وAgentLab وagent-memory-store وlocal-llm-ios مسجلة سابقاً في THIRD_PARTY.md).

| المستودع | الترخيص | آخر تحديث | الاعتماديات | القرار |
|---|---|---|---|---|
| anthropics/skills | Apache-2.0 لكل مهارة (ملف LICENSE داخل كل مجلد) | 2026-12-04 | لا شيء (تعليمات + سكربتات صغيرة) | **مدمج**: مهارتا `frontend-design` و`webapp-testing` أُضيفتا كمهارات مدمجة (commit c82f95bc9d46) مع NOTICE، وهو المصدر الافتراضي لمحرك اكتشاف المهارات مع فحص كل مهارة على حدة. |
| modelcontextprotocol/python-sdk | MIT | 2026-11-05 | مكتبات pydantic/anyio/httpx في الحزمة الفرعية | **مرجع للبروتوكول فقط**: WONBA يستخدم عميل MCP خاصاً به بالمكتبة القياسية حتى يبقى المحرك خفيفاً ويعمل على الآيباد. |
| browser-use/browser-use | MIT | 2026-12-05 | 10 منها pydantic-ai وgoogle-genai وmcp | **غير مدمج الآن**: اعتماديات ثقيلة ومرتبطة بمزودين سحابيين؛ WONBA يقود Chrome فعلياً عبر Playwright لاختبار المواقع. مرشح كإضافة اختيارية لاحقاً. |
| microsoft/UFO | MIT | 2026-10-14 | مشروع ويندوز كبير | **مرجع** لأنماط UI Automation؛ التحكم الفعلي في WONBA عبر pywinauto/UIA. |
| trycua/cua | MIT | 2026-12-05 | مزودون سحابيون + أجهزة افتراضية | **غير مدمج**: يعتمد على أجهزة افتراضية ومزودين سحابيين؛ WONBA يعزل عبر Windows Sandbox وJob Objects ومساحة عمل معزولة. |
| mem0ai/mem0 | Apache-2.0 | 2026-11-27 | qdrant-client وopenai وposthog وsqlalchemy | **غير مدمج**: يحتاج قاعدة متجهات ونموذج تضمين سحابي افتراضياً، ويرسل قياسات posthog؛ ذاكرة WONBA محلية (SQLite) وتعمل بدون إنترنت. |
| python-openxml/python-docx، scanny/python-pptx | MIT | — | lxml | **مستخدمة** في محرك المستندات (استيراد كسول). |
