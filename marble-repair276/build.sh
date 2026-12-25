#!/bin/bash
set -eu
cd "$(dirname "$0")"
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
cp -r ../marble-wallet-r63/{src,res,assets,AndroidManifest.xml,build.sh,patch_framework_hex.py} "$work/"
cp IsolationEntry.java "$work/src/cn/syhx/tsmcompat/"
bash "$work/build.sh"
cp "$work/wallet-compat.apk" .
bash build-gallery.sh
bash ../marble-hook-r63/settings-app/build_check.sh "$PWD/MarbleHookSettings.apk"
