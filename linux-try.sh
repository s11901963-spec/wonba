#!/bin/bash
# Installs what linux-build.sh built, tries it, installs it again over itself, removes it; then the same in other Linux systems.
set -uo pipefail
cd "$(dirname "$0")"
mkdir -p report
FILE="$(ls dist/NEXORA-Linux*.run)" LOG="report/$(uname -m).txt" BAD=0
note() { echo "$*" | tee -a "$LOG"; }
note "Linux: $(. /etc/os-release; echo "$PRETTY_NAME") $(uname -m), glibc $(getconf GNU_LIBC_VERSION), $(du -m "$FILE" | cut -f1) MB file"
sh "$FILE" 2>&1 | tee -a "$LOG" || BAD=1
note "On disk: $(du -sm ~/.local/opt/nexora | cut -f1) MB; service: $(systemctl --user is-active nexora 2>&1)"
python3 try.py "report/$(uname -m).json" "$HOME/.local/bin/nexora" || BAD=1
cp ~/.local/share/nexora/logs/nexora.log "report/$(uname -m).log" 2>/dev/null
sh "$FILE" 2>&1 | tail -n 2 | tee -a "$LOG"
note "Factories kept after the update: $(~/.local/opt/nexora/python/bin/python3 -I -c "import sqlite3,os; print(sqlite3.connect(os.path.expanduser('~/.local/share/nexora/data/nexora.db')).execute('select count(*) from plants').fetchone()[0])")"
sh "$FILE" --remove 2>&1 | tee -a "$LOG"
[ ! -e ~/.local/opt/nexora ] && [ ! -e ~/.local/bin/nexora ] && [ -e ~/.local/share/nexora/data/nexora.db ] || { note "Removing it did not do what it promises."; BAD=1; }
for IMAGE in ubuntu:20.04 debian:12 fedora:latest rockylinux:9 opensuse/tumbleweed; do
  NAME="$(uname -m)-$(echo "$IMAGE" | tr ':/' '--')"
  if docker run --rm -e NEXORA_ROOT=1 -v "$PWD:/box" -w /box "$IMAGE" sh -c "sh $FILE >report/$NAME.txt 2>&1; /root/.local/opt/nexora/python/bin/python3 -I try.py report/$NAME.json /root/.local/bin/nexora"; then note "$IMAGE: works"; else note "$IMAGE: FAILED"; BAD=1; fi
done
sudo chown -R "$(id -u)" report 2>/dev/null
exit $BAD
