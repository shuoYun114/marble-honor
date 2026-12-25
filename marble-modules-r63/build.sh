#!/bin/bash
set -eu
cd "$(dirname "$0")"
android=/mnt/d/dev_tools/android-sdk/platforms/android-35/android.jar
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
javac --release 11 -encoding UTF-8 -classpath "$android" -d "$tmp" $(find ../marble-hook-r63/core/src -name '*.java' |sort)
d8 --min-api 30 --lib "$android" --output "$tmp" $(find "$tmp" -name '*.class'|sort)
bash ../marble-hook-r63/settings-app/build_check.sh "$tmp/MarbleHookSettings.apk"
mv "$tmp/classes.dex" marblehook-core.dex
mv "$tmp/MarbleHookSettings.apk" .
sha256sum marblehook-core.dex MarbleHookSettings.apk
