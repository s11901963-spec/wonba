# معمارية WONBA

```
المستخدم ─► الواجهة (ui/server.py + static) أو سطر الأوامر (cli.py)
              │  HTTP + SSE على 127.0.0.1 برمز دخول
              ▼
        المنسّق agent/orchestrator.py ──► النموذج المحلي llm/client.py (Ollama / llama.cpp / OnDevice LLM)
              │  أو الأوامر المباشرة (/run …) بلا نموذج
              ▼
        منفّذ الأدوات agent/tools.py: تحقق من المعاملات ← تحليل المخاطر ← الموافقة ← التنفيذ ← التدقيق ← حجب الأسرار
              ▼
  ┌───────────────┬────────────────┬───────────────┬──────────────┬──────────────┐
  exec/terminal    control/files    control/system  control/desktop dev/* (toolchain,
  طرفية حقيقية     ملفات + تراجع    عمليات/خدمات/   فأرة/لوحة مفاتيح github, projects)
  PTY / ConPTY                     برامج/إعدادات   UIA / OCR
              ▼
  core: events (ناقل الأحداث) · audit (سجل بسلسلة SHA-256) · approval · risk · undo · stop · db (SQLite)
```

| الطبقة في المواصفات | الوحدة |
|---|---|
| Chat Interface | `wonba/ui/`, `wonba/cli.py` |
| Local AI Brain | `wonba/llm/client.py` |
| Task Planner and Orchestrator | `wonba/agent/orchestrator.py` |
| Long-Term Memory | `wonba/memory/store.py` (SQLite FTS5 مع تطبيع عربي) |
| Computer Vision | `wonba/control/desktop.py` (لقطات، OCR، شجرة UIA) |
| Windows Control Layer | `wonba/control/desktop.py`, `wonba/control/system.py` |
| Filesystem Controller | `wonba/control/files.py` |
| Process and Service Manager | `wonba/control/system.py` |
| PowerShell Executor / Code Execution Engine | `wonba/exec/terminal.py`, `wonba/exec/inproc.py` |
| Application Controller | `wonba/control/system.py` |
| Device and Hardware Inspector / Digital Twin | `wonba/twin/twin.py` |
| Permission and Approval Engine | `wonba/core/approval.py`, `wonba/core/risk.py` |
| Sandbox and Audit System | `wonba/exec/sandbox.py`, `wonba/core/audit.py` |
| Verification and Recovery Engine | المنسّق + `dev/projects.py` (اختبار ← إصلاح ← إعادة اختبار) + `core/undo.py` |

## مبادئ
- **الصدق في العرض:** كل ما تعرضه الواجهة يأتي من حدث حقيقي في ناقل الأحداث. معلومات الأمر (الصدفة، المجلد، رقم العملية) تُعرض في شريط منفصل فوق الطرفية، والطرفية لا تعرض إلا البايتات الفعلية للعملية.
- **مسار واحد للتنفيذ:** الواجهة وسطر الأوامر والنموذج كلها تمر عبر نفس محرك المخاطر والموافقات والسجل.
- **مرونة المنصات:** النواة مكتبة Python القياسية فقط؛ الاعتمادات الاختيارية تُحمَّل عند الحاجة، والوحدة التي تفشل في التحميل تُعطَّل وتظهر في `wonba doctor` بدل إسقاط البرنامج.
- **الحالة:** `%LOCALAPPDATA%\WONBA` على Windows (أو `~/.local/share/wonba`)، ومجلد العمل المعزول `~/WONBA_Workspace`.

## واجهة HTTP (مختصر)
كلها تتطلب الترويسة `X-WONBA-Token` (أو `?token=` لـ SSE): `GET /api/status`, `GET /api/events` (SSE),
`POST /api/chat`, `GET|POST /api/approvals[/id]`, `POST /api/stop|resume`, `/api/terminal/{sessions,shell,run,<id>/input,resize,kill,output}`,
`/api/commands`, `/api/files[/read|/changes]`, `/api/audit[/verify]`, `/api/undo[/id]`, `/api/tasks[/id/resume]`,
`/api/skills[...]`, `/api/models`, `POST /api/config`, `/api/twin/{inventory,health,snapshot}`, `/api/projects`, `/api/doctor`, `/api/tools`.
