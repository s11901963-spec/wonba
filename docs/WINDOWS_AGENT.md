# Windows Agent: real computer control

Everything below is real input to the real desktop. Each tool returns evidence (exit code, window state before/after, file size and
SHA-256, process stats) so the result can travel unchanged through the device agent to the website.

## Tools and approval categories

| Tool | Module | Category | Evidence returned |
|---|---|---|---|
| `screen_observe`, `screen_find_text`, `window_list`, `ui_*`, `mouse_*`, `key_press`, `keyboard_type` | desktop (existing) | read / ui_control | see code |
| `window_manage` (minimize, maximize, restore, move, resize, close) | desktop | `ui_control`; **close adds `destructive`** | `before` / `after` state (rect, size, minimized, maximized, exists), `effective`, `closed`, backend |
| `screen_describe` | desktop | read | screenshot path, active window, windows (title, process, pid, rect, state), OCR text blocks with boxes, UIA elements (Windows), one `description` string |
| `app_open` | system | `execute` for a known safe viewer, otherwise **`system_change`** (+ `execute`) | pid, running, exit_code, process exe/cmdline, windows it opened |
| `app_close` | system | `destructive`; a forced kill asks a **second, separate approval** (`app_close_force`, destructive) | closed windows, still_running, forced, exit codes |
| `process_list` | system | read | pid, name, cpu %, memory MB, threads, ppid; system CPU/RAM totals |
| `process_watch` | system | read | samples (cpu, mem, threads) over N seconds, min/avg/max, ended + exit code |
| `process_kill` | system | `process_control` + **`destructive`** | target name/exe/cmdline, killed pids, exit code, `exists_after` |
| `download_file` | downloads | **`download`** + `network` (+ write checks on the destination); `network=True` so it is off in offline mode | path, size, sha256, verified, content type, executable flag, resume info |
| `app_launch` (existing) | system | `execute` | pid, method |

### Why `app_open` is `system_change` by default
Starting an arbitrary program or script can do anything the user can. Only display-only viewers (`SAFE_VIEWERS` in
`wonba/control/system.py`: notepad, calc, mspaint, wordpad, eog, evince, xmessage, ...) are downgraded to `execute`, and only when the
arguments are plain (no leading `-`/`/` options, no executable/script extensions, no shell metacharacters). Everything else needs the
mandatory separate approval each time.

### Safety rules
- `process_kill` and `app_close` refuse WONBA's own PID, WONBA's parents, PID 0/1/4 and critical system processes (`CRITICAL_PROCS` plus
  `EXTRA_CRITICAL`: csrss, lsass, svchost, dwm, explorer, systemd, sshd, display managers, ...). The refusal is returned as evidence.
- `app_close` is graceful first: it posts WM_CLOSE / WM_DELETE_WINDOW to the program's windows (or SIGTERM / `taskkill` without `/F` when it has
  no windows) and waits. Force is used only when `force=true`, the program is still running, and the user approves the second request.
- `window_manage close` is a close *request*: if the program asks to save, `closed` is false and the note says so.
- Downloads never execute anything. Executables and scripts (extension, content type or magic bytes) are flagged `executable: true`.
  Only http/https is accepted, redirects to other schemes and URLs with embedded credentials are refused.

## Windows vs Linux implementation
- **Windows**: `user32` through ctypes (`ShowWindowAsync`, `SetWindowPos`, `PostMessageW(WM_CLOSE)`, `IsIconic`, `IsZoomed`, `GetWindowRect`); window
  list and UI Automation through pywinauto; `app_open` resolves path, `App Paths` registry, Start menu `.lnk` files, then `Get-StartApps`
  (Store apps); OCR via Windows OCR (winrt) with Tesseract fallback.
- **Linux/X11**: python-xlib. With an EWMH window manager: `_NET_WM_STATE`, `WM_CHANGE_STATE`, `_NET_MOVERESIZE_WINDOW`,
  `_NET_ACTIVE_WINDOW`. Without a window manager (bare Xvfb) the same actions are done directly (unmap/map, `ConfigureWindow`, saved geometry).
  Close always uses `WM_DELETE_WINDOW`. No `xdotool`/`wmctrl` is required.

## Downloads
`download_file(url, dest, expected_sha256, resume, overwrite)`
- `dest` is a file path or a folder (ending in `/`); relative paths are inside the workspace, other locations add `write_outside`.
- Size cap: setting `downloads.max_mb` (default 500). Checked against `Content-Length` before writing and again while streaming (the partial
  file is removed when the cap is exceeded).
- Resume: data is written to `<dest>.part`; if the connection drops the partial file is kept and the next call sends `Range` (with `If-Range`
  from the saved ETag). A `200` reply restarts from zero; a mismatching `206` is refused.
- `sha256` is always returned; with `expected_sha256` a mismatch deletes the file and returns an error.
- Progress: `download_started`, `download_progress`, `download_finished` events on the event bus; `download_start` / `download_done` /
  `download_failed` records in the audit log.

## Registration
`App.MODULES` needs one more entry (the lead adds it): `("downloads", "wonba.control.downloads", "Downloader")`.

## What could not be verified on the build machine
Windows paths (user32 window management, UI Automation, App Paths / Start menu resolution, Windows OCR) are written but only run on Windows.
The EWMH (window manager present) X11 path is also untested because no window manager is installed here; the direct X11 path is tested on Xvfb.
