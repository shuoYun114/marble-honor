#!/bin/bash
set -eu
cd "$(dirname "$0")"
android=/mnt/d/dev_tools/android-sdk/platforms/android-35/android.jar
tmp=$(mktemp -d)
trap 'rm -rf "$tmp"' EXIT
javac --release 11 -classpath "$android" -sourcepath ../marble-hook-r63/core/src -d "$tmp" GalleryCompat.java
d8 --min-api 30 --lib "$android" --classpath "$tmp" --output "$tmp" "$tmp"/cn/syhx/marblehook/gallery/*.class
TZ=UTC touch -t 200001010000 "$tmp/classes.dex"
(cd "$tmp" && TZ=UTC python3 -B -m zipfile -c gallery-compat.apk classes.dex)
mv "$tmp/gallery-compat.apk" .
sha256sum gallery-compat.*
