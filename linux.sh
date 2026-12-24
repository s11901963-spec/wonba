#!/bin/sh
# NEXORA for Linux. This one file holds everything; it installs for you alone and needs no administrator:
#     sh NEXORA-Linux.run            install, or put a newer version in place of the old one
#     sh NEXORA-Linux.run --remove   take the program away; what your factory told it stays
# Below this script lies a packed folder.
set -eu
VERSION="@VERSION@" MACHINE="@MACHINE@" SUM="@SUM@" LINES="@LINES@"
case "${LC_ALL:-${LC_MESSAGES:-${LANG:-en}}}" in ar*) AR=1 ;; *) AR= ;; esac
say() { if [ -n "$AR" ]; then printf '%s\n' "$1"; else printf '%s\n' "$2"; fi; }
fail() { say "$1" "$2" >&2; exit 1; }

HOME_DIR="${HOME:?}"
PROGRAM="${NEXORA_PROGRAM:-$HOME_DIR/.local/opt/nexora}"
DATA="${NEXORA_HOME:-${XDG_DATA_HOME:-$HOME_DIR/.local/share}/nexora}"
BIN="$HOME_DIR/.local/bin/nexora"
SHARE="${XDG_DATA_HOME:-$HOME_DIR/.local/share}"
MENU="$SHARE/applications/nexora.desktop"
ICON="$SHARE/icons/hicolor/256x256/apps/nexora.png"
UNIT="$HOME_DIR/.config/systemd/user/nexora.service"
systemd() { command -v systemctl >/dev/null 2>&1 && systemctl --user show-environment >/dev/null 2>&1; }
stop() { [ -x "$PROGRAM/python/bin/python3" ] && "$PROGRAM/python/bin/python3" -m nexora.desktop stop >/dev/null 2>&1 || true; }

if [ "${1:-}" = "--remove" ]; then
  stop
  [ -x "$PROGRAM/python/bin/python3" ] && "$PROGRAM/python/bin/python3" -m nexora.desktop autostart-off >/dev/null 2>&1 || true
  rm -rf "$PROGRAM" "$BIN" "$MENU" "$ICON" "$UNIT"
  systemd && systemctl --user daemon-reload || true
  say "أُزيل البرنامج. بيانات مصنعك باقية في: $DATA" "The program is gone. Your factory's data is still in: $DATA"
  exit 0
fi

[ "$(uname -s)" = Linux ] || fail "هذا الملف لنظام لينكس فقط." "This file is for Linux only."
[ "$(uname -m)" = "$MACHINE" ] || fail "هذا الملف لمعالج $MACHINE، ومعالج هذا الجهاز $(uname -m). نزّل الملف الآخر." "This file is for $MACHINE processors; this computer has $(uname -m). Get the other file."
if [ "$(id -u)" = 0 ] && [ -z "${NEXORA_ROOT:-}" ]; then
  fail "شغّله بحسابك العادي بدون sudo. NEXORA لا يحتاج صلاحيات المدير." "Run it as yourself, without sudo. NEXORA needs no administrator."
fi
LIBC="$(getconf GNU_LIBC_VERSION 2>/dev/null | cut -d' ' -f2 || true)"
[ -n "$LIBC" ] || fail "يحتاج NEXORA نظامًا يعمل بمكتبة glibc، مثل Ubuntu أو Debian أو Fedora." "NEXORA needs a system with glibc, such as Ubuntu, Debian or Fedora."
[ "$(printf '%s\n2.28\n' "$LIBC" | sort -V | head -n1)" = 2.28 ] || fail "هذا النظام قديم. يحتاج NEXORA إلى Ubuntu 20.04 أو Debian 10 أو أحدث." "This system is too old. NEXORA needs Ubuntu 20.04, Debian 10 or newer."

say "أتحقق من الملف…" "Checking the file…"
[ "$(tail -n "+$LINES" "$0" | sha256sum | cut -d' ' -f1)" = "$SUM" ] || fail "الملف ناقص أو تالف. نزّله مرة أخرى." "The file is incomplete. Download it again."
stop
mkdir -p "$(dirname "$PROGRAM")"
NEW="$PROGRAM.new"
rm -rf "$NEW"
mkdir -p "$NEW"
say "أفكّ NEXORA $VERSION…" "Unpacking NEXORA $VERSION…"
tail -n "+$LINES" "$0" | tar -xz -C "$NEW" || { rm -rf "$NEW"; fail "لم يكتمل التركيب. تأكد من وجود مساحة ٥٠٠ ميجابايت." "It could not be unpacked. Make sure that 500 MB are free."; }
rm -rf "$PROGRAM"
mv "$NEW" "$PROGRAM"

mkdir -p "$(dirname "$BIN")" "$(dirname "$MENU")" "$(dirname "$ICON")"
printf '#!/bin/sh\nexec "%s/python/bin/python3" -m nexora.desktop "$@"\n' "$PROGRAM" >"$BIN"
chmod 755 "$BIN"
cp "$PROGRAM/app/nexora.png" "$ICON"
printf '[Desktop Entry]\nType=Application\nName=NEXORA\nComment=Factory intelligence\nComment[ar]=ذكاء المصنع\nExec="%s" start\nIcon=nexora\nTerminal=false\nCategories=Office;Science;\n' "$BIN" >"$MENU"
if systemd; then
  mkdir -p "$(dirname "$UNIT")"
  printf '[Unit]\nDescription=NEXORA\n\n[Service]\nExecStart="%s/python/bin/python3" -m nexora.desktop run\nRestart=on-failure\nRestartSec=5\n\n[Install]\nWantedBy=default.target\n' "$PROGRAM" >"$UNIT"
  systemctl --user daemon-reload
  loginctl --no-ask-password enable-linger >/dev/null 2>&1 </dev/null || true   # so that it also runs before anybody has signed in
fi
"$BIN" autostart-on || true
if [ -n "${DISPLAY:-}${WAYLAND_DISPLAY:-}" ]; then "$BIN" start; else "$BIN" start --no-browser; fi
say "جاهز. افتحه في أي وقت من قائمة البرامج، أو بالأمر: nexora" "Ready. Open it any time from the menu of programs, or with the command: nexora"
exit 0
