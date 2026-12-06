#!/usr/bin/env bash
# Linux packages from the PyInstaller folder dist/WONBA: .tar.gz, .deb and AppImage.
#   VERSION=0.1.0 bash packaging/linux/build.sh
set -euo pipefail
VERSION="${VERSION:-0.0.0}"
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
DIST="$ROOT/dist"
APP="$DIST/WONBA"
ICON="$ROOT/packaging/assets/wonba.png"
test -x "$APP/WONBA" || { echo "build dist/WONBA with PyInstaller first" >&2; exit 1; }
DESKTOP='[Desktop Entry]
Type=Application
Name=WONBA
Comment=WONBA - AI assistant that really runs tasks on your computer
Exec=wonba
Icon=wonba
Terminal=true
Categories=Utility;Development;'

# 1) portable tarball
tar -C "$DIST" -czf "$DIST/WONBA-Linux-x86_64.tar.gz" WONBA

# 2) Debian/Ubuntu package: /opt/wonba + /usr/bin/wonba + menu entry
PKG="$DIST/deb"; rm -rf "$PKG"
mkdir -p "$PKG/DEBIAN" "$PKG/opt" "$PKG/usr/bin" "$PKG/usr/share/applications" "$PKG/usr/share/icons/hicolor/256x256/apps"
cp -a "$APP" "$PKG/opt/wonba"
ln -s /opt/wonba/WONBA "$PKG/usr/bin/wonba"
printf '%s\n' "$DESKTOP" > "$PKG/usr/share/applications/wonba.desktop"
cp "$ICON" "$PKG/usr/share/icons/hicolor/256x256/apps/wonba.png"
cat > "$PKG/DEBIAN/control" <<CTRL
Package: wonba
Version: $VERSION
Section: utils
Priority: optional
Architecture: amd64
Maintainer: WONBA <noreply@wonba.app>
Description: WONBA - AI assistant that really runs tasks on your computer
 Local engine with its own UI, model tiers, approvals, audit log and emergency stop.
CTRL
dpkg-deb --build --root-owner-group "$PKG" "$DIST/WONBA-Linux-amd64.deb" >/dev/null

# 3) AppImage (one file that runs on most distributions); built on the CI machine
if [ "${SKIP_APPIMAGE:-0}" = "1" ]; then ls -la "$DIST"/WONBA-Linux-*; exit 0; fi
TOOL="${APPIMAGETOOL:-$DIST/appimagetool}"
if [ ! -x "$TOOL" ]; then
  curl -fsSL -o "$TOOL" https://github.com/AppImage/appimagetool/releases/download/continuous/appimagetool-x86_64.AppImage
  chmod +x "$TOOL"
fi
AD="$DIST/WONBA.AppDir"; rm -rf "$AD"
mkdir -p "$AD/usr"
cp -a "$APP" "$AD/usr/wonba"
printf '%s\n' "$DESKTOP" > "$AD/wonba.desktop"
cp "$ICON" "$AD/wonba.png"
cat > "$AD/AppRun" <<'RUN'
#!/bin/sh
HERE="$(dirname "$(readlink -f "$0")")"
exec "$HERE/usr/wonba/WONBA" "$@"
RUN
chmod +x "$AD/AppRun"
ARCH=x86_64 "$TOOL" --appimage-extract-and-run "$AD" "$DIST/WONBA-Linux-x86_64.AppImage" >/dev/null
ls -la "$DIST"/WONBA-Linux-*
