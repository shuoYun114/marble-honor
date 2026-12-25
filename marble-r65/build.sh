#!/bin/bash
# Reuse the r64 runtime and package the r65 settings and builtin APKs.
set -euo pipefail
cd "$(dirname "$0")"
if [ -e out ]; then echo "r65 APKs already staged" >&2; exit 1; fi
work=$(mktemp -d ../.build-r65.XXXXXX)
trap 'rm -rf "$work"' EXIT
cp -r ../marble-hook-r63/{build.sh,builtin,core,native} ../marble-r64/settings-app "$work/"
cp -r settings-app/. "$work/settings-app/"
cp ../marble-r64/MarbleHookRuntime.java "$work/core/src/cn/syhx/marblehook/core/"
cp "$work/settings-app/src/cn/syhx/marblehook/Scope.java" "$work/core/src/cn/syhx/marblehook/"
cp ../marble-r64/BuiltinEntry.java "$work/builtin/src/cn/syhx/marblehook/builtin/"
sed -i 's/versionCode="63"/versionCode="65"/;s/versionName="r63"/versionName="r65"/' "$work/builtin/AndroidManifest.xml"
bash "$work/build.sh"
cmp "$work/out/marblehook-core.dex" ../marble-r64/out/marblehook-core.dex
mkdir out
cp "$work"/out/{marblehook-builtin.apk,MarbleHookSettings.apk} out/
sha256sum out/*
