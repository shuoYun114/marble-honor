#!/bin/bash
# Build without changing the frozen r63 inputs. Only the Java artifacts go in r64.
set -euo pipefail
cd "$(dirname "$0")"
android=/mnt/d/dev_tools/android-sdk/platforms/android-35/android.jar
work=$(mktemp -d ../.build-r64.XXXXXX)
trap 'rm -rf "$work"' EXIT
cp -r ../marble-hook-r63/{build.sh,builtin,core,native} settings-app "$work/"
cp MarbleHookRuntime.java "$work/core/src/cn/syhx/marblehook/core/"
cp settings-app/src/cn/syhx/marblehook/Scope.java "$work/core/src/cn/syhx/marblehook/"
cp BuiltinEntry.java "$work/builtin/src/cn/syhx/marblehook/builtin/"
sed -i 's/versionCode="63"/versionCode="64"/;s/versionName="r63"/versionName="r64"/' "$work/builtin/AndroidManifest.xml"
bash "$work/build.sh"
mkdir "$work/gallery"
javac --release 11 -classpath "$android" -sourcepath "$work/core/src" -d "$work/gallery" GalleryCompat.java
d8 --min-api 30 --lib "$android" --classpath "$work/gallery" --output "$work/gallery" "$work"/gallery/cn/syhx/marblehook/gallery/*.class
dexdump -c "$work/gallery/classes.dex"
TZ=UTC touch -t 200001010000 "$work/gallery/classes.dex"
(cd "$work/gallery" && TZ=UTC python3 -B -m zipfile -c ../out/gallery-compat.apk classes.dex)
mkdir -p out
cp "$work"/out/{marblehook-core.dex,marblehook-builtin.apk,MarbleHookSettings.apk,gallery-compat.apk} out/
sha256sum out/*
