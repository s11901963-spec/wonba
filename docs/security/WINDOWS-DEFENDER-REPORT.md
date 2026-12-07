# WONBA on Windows: Microsoft Defender, SmartScreen and security report

Date: 2026-12-07. Scope: the Windows desktop app (WONBA.exe, its installer and portable zip), version 1.5.0 as
published and the 1.6.0 build. Everything below marked **tested** was run on real Windows in CI (GitHub-hosted
Windows Server 2025, Microsoft Defender engine 1.1.26100.4, platform 4.18.26100.4, signatures 1.463.651.0).
Windows 10/11 client machines were **not** tested directly (see "Not tested").

## 1. Root cause

**Microsoft Defender does not detect WONBA.** The published v1.5.0 installer and zip, the unzipped app, and the
installed app were scanned with fresh signatures, cloud lookups on and the runner's blanket exclusions removed:
no threat, no Defender event. A fresh 1.6.0 build was scanned again with real-time and behavior protection on,
then installed, started and uninstalled: still clean (reports: `shots` branch, `defender/v1.5.0/` and
`defender/build-7d825cf/`).

What stops a download or first start on a normal PC is therefore almost certainly **SmartScreen reputation**,
not a malware detection:

| What the user sees | What it is | Why WONBA gets it |
|---|---|---|
| Edge: "… isn't commonly downloaded" | SmartScreen download reputation | new file, few downloads (v1.5.0 installer: 1 download) |
| "Windows protected your PC" | SmartScreen app reputation | unsigned exe with no reputation yet |
| "Threat found" / quarantined | Defender detection | **not reproduced**: needs the threat name from the user's Protection history |

Why WONBA is a likely candidate for reputation warnings (and, on some machines, for cloud machine-learning
verdicts): it was unsigned, its exe had **no file properties** (no publisher, product or version), it used
**PyInstaller's prebuilt bootloader** (the same few kilobytes of code that thousands of malware samples also
ship), and the app itself combines capabilities that malware also uses: synthetic mouse/keyboard input, screen
capture, PowerShell, process control and network access. None of these is a defect on its own; together, in an
unknown unsigned file, they raise suspicion. That is what the changes below address, without removing any of them.

## 2. Security audit

| Area | Found | Risk | Status |
|---|---|---|---|
| PyInstaller packaging | one-folder app (good: no self-extracting onefile); prebuilt bootloader; no version resource; console window | prebuilt bootloader shared with malware; anonymous exe | **fixed**: bootloader compiled from source on the build machine; full version resource; console kept visible on purpose |
| SendInput / user32 | `ctypes.windll.user32.SendInput` for typing and clicks; `RegisterHotKey` for the emergency stop | documented APIs; no keyboard hooks (`SetWindowsHookEx`), no `GetAsyncKeyState` key logging | **kept** (Computer Use) |
| PyAutoGUI / pywinauto / UI Automation / OCR | official UI Automation and Windows.Media.Ocr | none beyond the above | **kept** |
| PowerShell | `-NoProfile -NonInteractive -ExecutionPolicy Bypass -EncodedCommand <base64>` from a hidden child | the classic malware command line; Bypass also ignores the machine's policy | **fixed**: a readable `.ps1` next to the command log, `-File`, `-ExecutionPolicy RemoteSigned` (a stricter policy set by an administrator still wins) |
| Process creation | shells started `CREATE_SUSPENDED`, put in a job, resumed with undocumented `ntdll!NtResumeProcess` | the suspended-start-then-resume pattern of process hollowing | **fixed**: documented `AssignProcessToJobObject` right after start; kill-on-close jobs kept |
| Process termination | job objects (kill-on-close), `TerminateJobObject` | none | kept |
| Files | per-user folders; approvals for sensitive steps; blocked extensions in skills | none found | kept |
| Registry | reads only: CPU name, installed programs, Run keys (inventory), App Paths, PATH | no writes to Run/RunOnce, services, scheduled tasks or Winlogon | kept; inventory stays on the device |
| Network / local server | UI server bound to 127.0.0.1, random token, Host and Origin checks, CORS only for the WONBA site; SaaS server defaults to 127.0.0.1 | none found | kept |
| Startup / persistence | none: no Run key, no scheduled task, no service, no startup folder; installer creates none (tested: 0 autostart entries) | none | kept |
| Privileges | refuses to run elevated unless `--allow-admin`; per-user install, `PrivilegesRequired=lowest`; manifest `asInvoker`, no UIAccess | none | kept and made explicit |
| Self-update | approval first, SHA-256 checked against the release's SHA256SUMS.txt, installer run after the app closes | silent install | **changed**: the installer's progress window is shown during an update |
| Audit log | append-only, SHA-256 hash chain, verifiable | none | kept |
| Secrets | `secrets.json` in the data folder with owner-only permissions | plain text at rest on Windows | **open**: move to DPAPI (`CryptProtectData`) |
| Emergency stop | Ctrl+Alt+Shift+X (RegisterHotKey) and the Stop button | none | kept |

Never done and not to be done: disabling or excluding Defender on users' machines, hiding processes or windows to
avoid detection, obfuscating code, or bypassing SmartScreen programmatically.

## 3. Packaging (1.6.0)

- **One build** for the release, the Windows CI and the Defender check: `packaging/windows/build.ps1`.
- **Reproducible inputs**: PyInstaller 6.22.3 and hooks 2026.10 pinned; Python 3.12; `WONBA-Windows-build-info.txt`
  records the commit, toolchain, the bootloader's SHA-256, every Python package version and the SHA-256 of each file.
- **Identity**: WONBA.exe carries CompanyName, ProductName, FileDescription, FileVersion, OriginalFilename and
  copyright; the installer carries the same plus publisher, support and update URLs. AppId unchanged.
- **Signing readiness**: `packaging/windows/sign.ps1` signs WONBA.exe, the installer and its uninstaller
  (SHA-256 + RFC 3161 timestamp) when the secrets `WONBA_SIGN_PFX` and `WONBA_SIGN_PASSWORD` exist. A signature
  proves the publisher and integrity; it does **not** guarantee SmartScreen or antivirus acceptance.
- **Install / uninstall**: per-user, no administrator rights, nothing starts with Windows; the uninstaller removes
  the app folder and shortcuts (tested: 0 files left). User data in `%LOCALAPPDATA%\WONBA` is kept on purpose.
- **Integrity for users**: release notes list each file's SHA-256; the download page shows it under each button.

## 4. Tests on real Windows

| Test | Result |
|---|---|
| Defender scan of published v1.5.0 installer, zip, unzipped and installed app | **clean** |
| Defender scan of the 1.6.0 build with real-time + behavior protection on | **clean** |
| Silent install for the user, start (UI answered), silent uninstall | **passed** (357 files installed, 0 left) |
| Full test suite on Windows (ConPTY, PowerShell, UI Automation, registry undo, OCR, job objects) | **passed** after the changes |
| Real Notepad + mouse/keyboard + Save As + file on the Desktop; Excel file written and read back | run with 1.6.0 (`computer-e2e`) |

**Not tested**: Windows 10/11 client machines, SmartScreen itself (it acts on files downloaded by a browser and
started from Explorer), Defender's block-at-first-sight with automatic sample submission (sample submission was
off on purpose), third-party antivirus.

## 5. If Defender ever detects a WONBA file: Microsoft false-positive submission

Only after a real detection (do not submit "just in case"):
1. From the user's Windows Security > Protection history: the exact **threat name** (e.g. `Trojan:Win32/…`),
   the file path and the time.
2. `Get-FileHash <file>`: confirm the SHA-256 matches the release's SHA256SUMS.txt (a mismatch means the file
   was changed after download: then it is not a false positive).
3. Re-run `defender-scan` on that release to see whether current signatures still detect it.
4. Submit **that exact file** at https://www.microsoft.com/en-us/wdsi/filesubmission as a **software developer**,
   signed in with the publisher's Microsoft account, selecting "Incorrectly detected as malware", with the threat
   name, the SHA-256, the GitHub release URL and a short description: "Open-source desktop assistant (PyInstaller
   one-folder app) that controls the desktop only with the user's approval; source: github.com/s11901963-spec/wonba".
5. Record Microsoft's determination and the submission ID in this file; after a "not malware" verdict, users can
   update signatures (`Update-MpSignature`).

## 6. Install and recovery guide (for users)

- **Edge says "isn't commonly downloaded"**: … > Keep > Show more > Keep anyway.
- **"Windows protected your PC"**: More info > Run anyway (shown because the app is not signed yet).
- **Check the file**: `Get-FileHash .\WONBA-Windows-x64-Setup.exe` must equal the SHA-256 on the download page.
- **Defender says a threat was found**: do not run it; send the threat name; do not add exclusions.
- **Uninstall**: Settings > Apps > WONBA > Uninstall (or the Start menu entry). Data stays in
  `%LOCALAPPDATA%\WONBA`; delete that folder to remove it too.
- **Stuck task**: Stop button, or Ctrl+Alt+Shift+X anywhere.

## 7. Code signing options (as of Dec 2026)

- **Azure Artifact Signing** (formerly Trusted Signing): about $9.99/month; public-trust identities only for
  organizations in the US, Canada, EU and UK and individuals in the US and Canada, so not for an individual in
  Saudi Arabia today.
- **SignPath Foundation**: free for open-source projects (OSI license, builds fully automated in CI, MFA, a
  published code-signing policy); the certificate names SignPath Foundation as publisher. WONBA has **no license
  file yet**, so it is not eligible until one is added.
- **OV certificate** from a CA (worldwide, a few hundred dollars a year, hardware token or cloud HSM).
- **EV certificates no longer give instant SmartScreen reputation**: OV and EV both build reputation over time.
- **Microsoft Store (MSIX)**: no SmartScreen warning, signed by Microsoft; needs a Store account and packaging work.

## 8. Open items

1. Threat name from the user's machine, if Defender (not SmartScreen) blocked it.
2. A code-signing route (above), then the two secrets.
3. Secrets at rest through DPAPI.
4. A lock file with hashes for every Windows dependency.
