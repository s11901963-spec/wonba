#!/bin/bash
# Builds NEXORA-Linux.run on a Linux computer of the same kind:  bash linux-build.sh 1.0.0
set -euo pipefail
cd "$(dirname "$0")"
VERSION="${1:-0.0.0}" MACHINE="$(uname -m)"
rm -rf build dist work && mkdir -p build dist work
# Python in a form that runs on any Linux, from Astral's builds, checked against the sum that GitHub gives for the file
curl -fsSL ${GH_TOKEN:+-H "Authorization: Bearer $GH_TOKEN"} https://api.github.com/repos/astral-sh/python-build-standalone/releases/latest -o work/release.json
read -r URL SUM < <(python3 - "$MACHINE" <<'PY'
import json, re, sys
found = [a for a in json.load(open("work/release.json"))["assets"] if re.fullmatch(rf"cpython-3\.13\.\d+\+\d+-{sys.argv[1]}-unknown-linux-gnu-install_only_stripped\.tar\.gz", a["name"])]
print(found[0]["browser_download_url"], found[0]["digest"].removeprefix("sha256:"))
PY
)
echo "$URL"
curl -fsSL "$URL" -o work/python.tar.gz
echo "$SUM  work/python.tar.gz" | sha256sum -c -
tar -xzf work/python.tar.gz -C build
tar -xzf payload.tar.gz -C build
PY=build/python/bin/python3
# Libraries that also run on systems a few years old, not only on ones as new as this
"$PY" -m pip install --disable-pip-version-check --no-deps --only-binary=:all: --python-version 3.13 --implementation cp $(for g in 2_28 2_27 2_26 2_24 2_17; do echo "--platform manylinux_${g}_$MACHINE"; done) --platform "manylinux2014_$MACHINE" --target build/packages -r requirements.lock
python3 slim.py build/packages
rm -rf build/packages/bin build/python/share build/python/include build/python/lib/python3.*/{test,idlelib,ensurepip,turtledemo,tkinter,lib2to3} build/python/lib/python3.*/site-packages/* build/python/lib/{tcl,tk,itcl,thread}* build/python/bin/{pip,idle,pydoc,2to3}*
SITE="$(ls -d build/python/lib/python3.*/site-packages)"
printf '%s\n' ../../../../app ../../../../packages >"$SITE/nexora.pth"   # Python looks here by itself, so no variable has to be set
"$PY" -m compileall -q -j 0 --invalidation-mode unchecked-hash build/app build/packages build/python/lib >/dev/null || true
tar --owner=0 --group=0 --sort=name -C build -cf - python app packages | gzip -9 >work/packed.tar.gz
NAME="NEXORA-Linux.run"; [ "$MACHINE" = aarch64 ] && NAME="NEXORA-Linux-ARM.run"
sed -e "s|@VERSION@|$VERSION|" -e "s|@MACHINE@|$MACHINE|" -e "s|@SUM@|$(sha256sum work/packed.tar.gz | cut -d' ' -f1)|" -e "s|@LINES@|$(($(wc -l <linux.sh) + 1))|" linux.sh >"dist/$NAME"
cat work/packed.tar.gz >>"dist/$NAME"
chmod 755 "dist/$NAME"
ls -l dist
