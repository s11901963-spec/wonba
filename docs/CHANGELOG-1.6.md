# WONBA 1.6.0

## Windows: download, install, Microsoft Defender
- One build script for the release, the Windows CI and the Defender check (`packaging/windows/build.ps1`).
- PyInstaller's bootloader is compiled on the build machine from source, instead of the prebuilt one that every
  PyInstaller app shares (a frequent cause of antivirus false positives).
- `WONBA.exe` and the installer carry real file properties (publisher, product, version); the installer lists its
  publisher, support and update addresses. Optional Authenticode signing when a certificate is configured.
- PowerShell commands run as a readable `.ps1` file under the `RemoteSigned` policy (no `-EncodedCommand`, no `Bypass`).
- Command shells join their job object through documented Windows calls (no suspended start resumed through ntdll).
- Every build is scanned by Microsoft Defender on real Windows (real-time and behavior protection on), then installed,
  started and uninstalled (`defender-scan` workflow). Release notes carry each file's SHA-256; the download page shows
  it and explains SmartScreen and Edge download warnings.

## Long tasks
- A task that asks for hours ("اشتغل عليها 8 ساعات", "طول الليل", "for 12 hours") runs on a time budget instead of
  the 40-step limit: 8 hours by default, what you ask for up to 72 hours. Stop and every approval work as always.

## Answers you can see
- Diagrams, charts (only from real numbers, with a check against what you gave), comparisons, steps, timelines,
  cards, file trees, formulas, image galleries and richer tables, in the website and the desktop app.

## Server
- A model that just failed is skipped for a while, so answers no longer wait for every unavailable provider.
- Searches and tasks get an answer from the free backup instead of "busy" when every main model is down.
- More providers (OpenRouter, NVIDIA, Groq, Cerebras, Moonshot) are used as soon as their keys are set;
  Kimi-level routes for ماكس and قوي.
- Evaluation traffic never spends the visitors' free backup.

## Training
- Bigger models train on free 16 GB machines (bfloat16 + gradient checkpointing from 1.5B parameters).
