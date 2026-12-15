# System: Arabic localization audit and fixes (Test D)

Owner of this part: no new module — this is an audit + a set of small, scoped edits across existing files
(`site/*.html`, `site/assets/*.js`, `wonba/ui/static/*.js`, `wonba/agent/*.py`, `wonba/control/desktop.py`,
`wonba/ui/server.py`). Status words: WORKING (checked with Playwright against the real running app, screenshots
taken), FOUND-AND-FIXED (a real leak was found, fixed, and re-checked), KNOWN REMAINING (found, not fixed, honestly
listed below), NOT CHECKED (ran out of time).

Nothing below is claimed fixed unless it was re-rendered (via Playwright, against either the static `site/` pages
loaded with `file://`, or the real desktop server started with `python -m wonba serve`) after the edit and visually
or textually re-verified.

## 0. Starting point (read before any edit)

The site (`site/*.html` + `site/assets/*.js`) and the desktop app (`wonba/ui/static/*`) were **already** Arabic-first:
every page ships `<html lang="ar" dir="rtl">` by default, CSS already uses logical properties
(`margin-inline-start`, `padding-inline-start`, `inset-inline`, …) in every stylesheet, and code/terminal/path blocks
already force `direction:ltr` locally (`.mono`, `.ltr`, `dir="ltr"` on editors, SQL panes, log panes). The site also
already has a **working, central i18n system** for the public marketing/app shell:

- `site/wonba-app.js` (used by `site/app.html`, the "classic" single-page app): a single `I18N` dictionary
  (`const I18N = {...}`, ~70 keys, each `[arabic, english]`), a `tr(key, ...args)` lookup, `data-i18n` /
  `data-i18n-ph` / `data-qk` attributes consumed by `applyLang()`, a `LANG` var persisted to
  `localStorage["wonba-lang"]`, and `applyLang()` itself flips `document.documentElement.lang`/`dir` and re-renders
  every `[data-i18n]` node. This is the "switch Arabic/English" system asked for in 2.5 — **it already exists and
  works**; it was not touched, per the instruction not to rebuild language switching that already works.
- Every other static page (`index.html`, `build.html`, `evolution.html`, `download.html`, `login.html`,
  `signup.html`, `account.html`, `models-lab.html`, `run.html`) is written directly in Arabic (no English fallback
  needed there — they do not expose a language switch, only `app.html` does).
- The desktop app (`wonba/ui/static/index.html` + `app.js`) is hard-coded Arabic only (no language switch at all);
  this was true before this pass and was not changed.

So most of this task was **audit**, not "add Arabic where there was none": find the real, concrete places where
English text still leaks into a page that is otherwise Arabic, verify each one by actually rendering the page, fix
it, and re-verify.

## 1. Method

1. Read every `site/*.html` and `site/assets/*.js` file, and `wonba/ui/static/index.html` + `app.js` +
   `skilltree.js` + `visual.js`, for Latin-letter strings in rendered output (not inside `<script>`/`<style>`,
   not CSS class names).
2. For every match, read the surrounding code to classify it as one of:
   - **UI text the end user sees** (needs a fix) — translated.
   - **A system prompt sent to the model** (e.g. `profile.js`'s `instruction` field, `visual.js`'s `GUIDE`,
     `build.js`'s code-generation prompts, `conversations.js`'s per-message context note) — left in English on
     purpose: these strings are never rendered in the DOM, they are concatenated into the text sent to the LLM, and
     translating them risks changing model behaviour for no visible benefit (out of scope: "لا تعرّب … حقول API").
   - **A real API/model identifier** (model ids like `gemini-2.5-flash`, tool names like `browser_click`, OS/package
     names like `Ubuntu 22.04`, `AppImage`, file paths, shell commands) — left as-is, per 2.3's explicit instruction
     not to translate identifiers whose meaning would break.
   - **A genuine leftover English UI/error string** — translated, see §2.
3. Ran the real app with Playwright (`python -m wonba serve --allow-admin --no-browser`) on a free port, took
   screenshots of every tab (chat, genesis, custom agents, code, work, design, evolution, live/screen control,
   brain, **memory**, terminal, files, monitor, log, skills, undo, settings) at desktop (1366×900) and mobile
   (390×844) widths, and a DOM-walking script that lists every visible text node (outside
   `script,style,code,pre,[dir=ltr],.mono,.ltr`) containing 3+ Latin letters, to catch what static reading could
   miss. Also opened every static `site/*.html` page the same way via `file://`.
4. For the static `site/*.html` pages this ran twice: once before any fix (baseline) and once after, to compare.
   For the desktop app this ran after each backend fix (a Python change needs the server process restarted; a
   static-file change does not).

## 2. Real leaks found and fixed (with evidence)

### 2.1 `site/assets/models-lab.js` (new "تطوير النماذج / models lab" owner dashboard)
Five category badges were hard-coded in English uppercase next to their Arabic titles:
`WEIGHT TRAINING`, `ADAPTER TRAINING`, `MEMORY IMPROVEMENT`, `SKILL ACQUISITION`, `PROMPT OPTIMIZATION` (rendered as
a `<span class="tag">`, styled `direction:ltr` — i.e. built to look like an English acronym on purpose).
**Fixed**: translated to `تدريب أوزان`, `تدريب محوّل`, `تحسين ذاكرة`, `اكتساب مهارة`, `تحسين تعليمات`, and removed the
forced `direction:ltr` on `.kind .tag` in `site/models-lab.html` (now reads naturally RTL, no bidi override needed
since the text is plain Arabic). Verified: `node --check` on the file, then a DOM-leak scan of
`file://.../models-lab.html` before and after — before the fix the five strings were present as leaks; after,
`leaks=[]`.

### 2.2 `site/assets/studio-server.js` (the Studio's embedded full-stack "app server" used by `build.html`)
This is the in-browser Node-like server that powers the "full-stack preview" of a site a user builds in the Studio.
Its state/error strings are shown directly in the Studio UI (`build.js`'s `renderServer()`/`renderServerView()`
reads `live.error` straight into `pill.title` and `#srvState`'s `textContent`, and into the request log via
`renderLog()`), not just logged. Nine English strings were leaking into that Arabic UI:
`"Only one SELECT, WITH, PRAGMA or EXPLAIN statement"`, `"The server took too long to answer"`,
`"The handler did not finish within … seconds …"`, `"The app's server is not running"` (×2),
`"The app's server was stopped"` (×2), `"The app's server stopped: " + msg`,
`"the studio could not load the server runtime (…)"`, `"the server did not start within 20 seconds"`,
`"The server is not running"`. **Fixed**: all nine translated in place (dynamic parts — the underlying JS error
message, SQL text — kept as-is, since those come from the user's own generated app code and are not ours to
translate). Verified by reading the file after edit and `node --check`; this is a browser-only module (iframe +
Web Worker), so it was checked by code reading, not by driving the Studio's full-stack preview end-to-end (that
needs a real multi-file generated app, out of scope for this pass — see "known remaining" below if anyone adds a
test for it later).

### 2.3 Desktop app — "live/screen control" tab, no-display error (`wonba/control/desktop.py`, `wonba/ui/server.py`)
**Found with a real screenshot**: opening the "🖥️ مراقبة حية" tab in this (headless) environment showed
`لا توجد شاشة على هذا الجهاز: no graphical display (DISPLAY not set)` — the Arabic prefix is from
`wonba/ui/static/app.js` (`$("#cu-status").textContent = "لا توجد شاشة على هذا الجهاز: " + r.capabilities.screen_error`,
pre-existing), but the exception message itself (`DesktopError("no graphical display (DISPLAY not set)")`,
raised in `wonba/control/desktop.py`, surfaced through `wonba/control/computer.py`'s `capabilities()` as
`screen_error`) was raw English. **Fixed**: translated every `DesktopError(...)` message that reaches the user this
way (`"no graphical display (DISPLAY not set)"` ×2, `"no graphical display"`, `"pyautogui unavailable: …"`,
`"fail-safe triggered: emergency stop activated"`), and the same English string duplicated in
`wonba/ui/server.py`'s `/live/screen` endpoint (`"no screen on this computer (no display)"`,
`"screen capture failed: …"`, used by `#live-none` on the "الشاشة الآن" panel). Verified: confirmed no other code
matches on the literal old English text (`grep` across the repo) before changing it, so nothing else breaks;
re-ran the real server and re-screenshotted the same tab — now reads
`لا توجد شاشة على هذا الجهاز: لا توجد شاشة رسومية (متغيّر DISPLAY غير معيَّن)` end to end.

### 2.4 Genesis / Project Engine task log (`wonba/agent/pm.py`, `wonba/agent/genesis.py`) — Part 3's "autonomous task status in Arabic"
This is exactly the feature Part 3 of the brief describes ("المستخدم لازم يشوف حالة المهام المستقلة بالعربي"). The
"🚀 الهدف" (Genesis) tab's task list renders each task's `evidence` entries verbatim as `"دليل: " + evidence` (see
`wonba/ui/static/app.js` line ~375), and the project's idle/stopped `reason` straight into `#gen-state`
(`(GEN_STATE[r.state] || r.state) + (r.reason ? " — " + r.reason : "")`). **Found with a real run**: planned and ran
a two-task Genesis project end to end in the real app; the finished-project line read
`الوقت: 0 من 60 دقيقة · بإشراف · ✅ تحقق الهدف — all tasks are done`, and the plan preview for a heuristic
(no-model) split showed `no model plan: split by the words of the request`. Both are hard-coded English strings from
the Python engine, not from the chat model. **Fixed** (all confirmed reachable through the UI, by reading the
exact call path from `app.js` back to the Python return value):
  - `pm.py`: `NO_RETRY` reason labels; `_idle_reason()`'s four messages (`"all tasks are done"`, the
    "no runnable task; …" / "tasks need resume: …" / "no runnable task (waiting on dependencies)" family, plus the
    embedded `active/done/failed/blocked` status word); every per-stage `(outcome, message, evidence)` tuple
    (`_s_understand`, `_s_analyze`, `_s_plan`, `_s_search_tools`, `_s_search_skills`, `_s_prepare_environment`,
    `_s_execute`, `_s_observe`, `_s_test`, `_why_failed`, `_s_fix`, `_s_verify`, `_s_save`, `_s_report`) — the
    message half of each (what shows as "دليل: …" in the UI) is now Arabic; technical identifiers inside them
    (file paths, orchestrator status codes, exception type names) were kept as-is.
  - `genesis.py`: every `{"error": "..."}" string returned by `preview`, `start`, `run`, `pause`, `stop`, `get`,
    `improve` (these are what `$("#gen-out").textContent = r.error` and the plan preview's `p.note` show verbatim),
    and the `reason=f"task failed: …"` set when a supervised run needs the user.
  - `wonba/agent/custom_agents.py` (🧩 الوكلاء المخصصة tab, the other new tab named in the brief): every
    `{"error": "..."}" from `create`/`update`/`delete`/`run`/`_check_tools`/`_t_run` — these are exactly what
    `$("#ca-out").textContent = r.ok ? "" : (r.error || "تعذّر الحفظ")` shows.
  Verified: re-ran the exact same Genesis project after the fix — the line now reads
  `✅ تحقق الهدف — اكتملت كل المهام`; called the four fixed API error paths directly through the running app's own
  `api()` helper (Playwright `page.evaluate`) and got back `اكتب الهدف`, `الاسم مطلوب`, `وكيل غير معروف`,
  `اختر أداة واحدة على الأقل` respectively.

### 2.5 Custom Agents tool picker — bidi/RTL bug, not a translation (`wonba/ui/static/app.js`, `caRenderTools`)
**Found with a real screenshot** (the 🧩 الوكلاء المخصصة tab, one of the tabs named in the brief as possibly built
without full RTL care): each real tool's name + English description (`browser_click — Click a numbered element…`)
was placed in a `<label>` with no explicit direction inside the page's `dir="rtl"` body. The browser's bidi
algorithm right-aligned the whole English sentence and, on the longer ones, overflowed past the panel's right edge
(`…workspace's downloads fo` was visibly cut off — real text overflow, exactly what 2.6 asks to catch). This is
**not** a translation problem (the tool names are real, registered tool identifiers like `browser_click`,
`fs_write`, `memory_save` — translating them would break the custom-agent tool-restriction feature, which matches
by exact name — and there are 69 such tool registrations across the codebase with English descriptions written for
the model, out of scope to rewrite here). It is an RTL-engineering bug: a block of real LTR technical content
inside an RTL container with no isolation. **Fixed**: `l.dir = "ltr"` on each tool's `<label>` in `caRenderTools()`
(`wonba/ui/static/app.js`). Verified with before/after screenshots
(`/tmp/arabic-test/real_ca_desktop.png` → right-aligned, overflowing; `/tmp/arabic-test/real_ca_fixed.png` → left
aligned, no overflow, every row fully visible) — not committed as repo files (they were scratch verification
output in `/tmp`, outside the repo), but the before/after is reproducible by reverting the one-line change and
reloading the الوكلاء المخصصة tab.

## 3. RTL engineering already correct (checked, not changed)

- `document.documentElement.dir` is `rtl` by default everywhere, flipped correctly by `app.html`'s existing
  `applyLang()`, and the desktop app has no switch (Arabic-only, `dir="rtl"` fixed in the HTML).
- Every stylesheet (`site/assets/*.css`, `wonba/ui/static/*.css`) already uses logical properties
  (`margin-inline-start/-end`, `padding-inline-start`, `border-inline-*`, `inset-inline`) for layout; a full
  `grep` for *physical* `left`/`right` properties found matches only inside deliberately-LTR blocks (code panes,
  file trees, SQL result tables, monospace output) — which is correct, not a bug (2.4 explicitly asks for code/
  terminal/paths to stay LTR inside an RTL page).
- Sidebar/tab order, icon direction and navigation flow were visually checked (desktop + mobile screenshots of
  every tab) and read correctly right-to-left; no mirrored icons or reversed nav order were found.
- Mixed Arabic/English content (e.g. model names inside Arabic sentences, `دليل: fs_read: /tmp/...` lines, file
  paths inside Arabic text) renders readably in every screenshot taken; no bidi scrambling was observed outside
  the one bug fixed in §2.5.

## 4. Known remaining (found, not fixed — being honest about scope/time)

- **`wonba/ui/server.py`** has at least 16 more `{"error": "..."}"` English strings on less-common paths (seen by
  `grep -n '"error":\s*"[a-z]' wonba/ui/server.py`: `"host not allowed"`, `"only the WONBA site may ask to link"`,
  `"missing or invalid token"`, `"cross-origin request refused"`, `"not found"` (×3), `"unknown or expired
  request"`, `"not a file"`, `"unknown skill"`, `"model manager unavailable"`, `"picture not found …"`,
  `"unknown run"`, `"unknown agent"`, `"this computer cannot train yet"`, …). Some of these are low-level HTTP
  errors (403/404) that a normal user is unlikely to ever see directly; others may reach a status line somewhere.
  Not all were individually traced to a UI call site the way §2's fixes were, for lack of time — a future pass
  should grep the same pattern, trace each to its UI consumer the way this pass did, and translate the ones that
  are genuinely user-facing.
- **`wonba/control/desktop.py`** still has ~20 more English `DesktopError(...)` messages for less common paths
  (window management: `"give title or handle"`, `"window not found: …"`, `"unknown action …"`, OCR:
  `"no OCR engine: …"`, UI Automation, `pywinauto`-specific errors, etc.). These surface as tool-call errors to the
  chat model (and from there the model usually explains the failure to the user in its own words, in Arabic,
  rather than the raw string — unlike the screen/no-display case in §2.3 which is read by `app.js` and shown
  completely raw). Only the ones with a confirmed raw-string UI path were translated; the rest are listed here
  rather than guessed at.
- **`wonba/agent/pm.py`'s `_markdown()` report** (the "📄 التقرير" button's output, rendered from
  `/api/genesis/{id}/report`) is bilingual **by design** (every heading is literally
  `"## المهام المكتملة / Completed tasks"`, etc.) — this looks like a deliberate dual-language audit-report
  convention already in the codebase, not a leftover; it was not changed, but is noted here in case the intent was
  actually "Arabic only" and not "bilingual on purpose".
  The handful of pure-English fallback bullets inside it (`"None."`, `"No verified evidence recorded."`,
  `"No files recorded."`, `"No errors recorded."`, `"- no stage recorded"`) were left as-is for the same reason.
- **69 `Tool(name, description, …)` registrations** across the codebase (`grep -c 'Tool("' wonba/**/*.py` → 69) have
  English descriptions, written for the model (and, as shown in §2.5, also displayed verbatim in the Custom Agents
  tool picker). Translating these was explicitly out of scope: they are both (a) real API-like identifiers/contracts
  the model and the custom-agent tool-restriction feature match against by exact content in some paths, and (b) a
  69-registration-wide change across the whole agent/tool layer, which is a different-sized task from "localize the
  UI chrome" and risks changing model tool-selection behaviour. The RTL *rendering* bug this caused (§2.5) was
  fixed; the *language* of the descriptions themselves was not changed.
- **Studio full-stack preview, end-to-end**: the `studio-server.js` fixes in §2.2 were verified by reading the
  code path, not by driving an actual generated multi-file full-stack app through the Studio's preview (building
  one from scratch inside this pass was out of scope); if a future pass has a saved full-stack project to open,
  it's worth re-confirming the "⏳ خادم متوقف / يعمل" states and the SQL console render fully in Arabic now.
- Mobile layout (390×844) was checked by screenshot for the static `site/*.html` pages and, after the fixes above,
  for the desktop app's chat/genesis/custom-agents/memory/brain/live/skills/settings tabs too — all read correctly
  RTL with no overflow, including the Custom Agents tool list after the §2.5 fix. Not every tab was screenshotted
  at every width (time), but the markup is shared across widths, so a leak found at one width is the same leak at
  the other.

## 5. What was deliberately *not* touched

- The existing `site/wonba-app.js` i18n system (`I18N`, `tr()`, `data-i18n`, `applyLang()`, the `langBtn` toggle) —
  it already works, per instructions not to rebuild a working language switch.
- Any system prompt / instruction text sent to the model (`profile.js`'s role `instruction` strings, `visual.js`'s
  `GUIDE`/`GUIDE_SHORT`, `build.js`'s code-generation prompts, `conversations.js`'s per-message context note,
  `pm.py`'s one "(Previous attempt failed: …)" prompt addendum) — never rendered in the DOM, so not part of Test D,
  and translating them risks changing model behaviour for a part of the system this task was not asked to touch.
- Model/API identifiers, tool names, package names, OS names, file paths, shell commands, URLs — kept as-is,
  per the explicit instruction not to translate things whose meaning would break.
- `IMPLEMENTATION_STATUS.md`, `KNOWN_ISSUES.md`, `NEXT_STEPS.md` — not touched, per the task's standing rule.
