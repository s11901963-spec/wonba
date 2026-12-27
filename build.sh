#!/bin/bash
# Builds the app with the tools of the Android SDK alone:  bash build.sh VERSION CODE      (needs www/, the browser edition)
set -euo pipefail
cd "$(dirname "$0")"; V="$1" CODE="$2"
SDK="${ANDROID_HOME:-$ANDROID_SDK_ROOT}"; TOOLS="$(ls -d "$SDK"/build-tools/3[5-9]* | sort -V | tail -1)"; LIB="$SDK/platforms/android-35/android.jar"
[ -f "$LIB" ] || yes | "$SDK"/cmdline-tools/latest/bin/sdkmanager "platforms;android-35" >/dev/null
rm -rf out && mkdir -p out/gen out/classes out/dex out/assets; cp -r www out/assets/www
"$TOOLS/aapt2" compile --dir res -o out/res.zip
"$TOOLS/aapt2" link -o out/app.apk -I "$LIB" --manifest AndroidManifest.xml -A out/assets --java out/gen --min-sdk-version 26 --target-sdk-version 35 --version-code "$CODE" --version-name "$V" --auto-add-overlay out/res.zip
javac -nowarn -source 17 -target 17 -encoding UTF-8 -classpath "$LIB" -d out/classes $(find src out/gen -name '*.java') 2>&1 | grep -v "^warning\|^Note\|bootstrap\|^[0-9]* warning" || true
[ -f out/classes/nexora/Main.class ] || { echo "It did not compile."; exit 1; }
"$TOOLS/d8" --release --lib "$LIB" --min-api 26 --output out/dex $(find out/classes -name '*.class')
(cd out/dex && zip -q ../app.apk classes.dex); "$TOOLS/zipalign" -f -p 4 out/app.apk out/NEXORA-unsigned.apk
echo "$(du -m out/NEXORA-unsigned.apk | cut -f1) MB, tools $(basename "$TOOLS")"
