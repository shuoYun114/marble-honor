#!/bin/bash
# Build all r66 artifacts without mutating any frozen r63/r64/r65 inputs.
set -euo pipefail
cd "$(dirname "$0")"

work=$(mktemp -d ../.build-r66.XXXXXX)
trap 'rm -rf "$work"' EXIT

echo "==> [1/2] Building MarbleHook r66 native + core + builtin + settings"
cp -r ../marble-hook-r63/{build.sh,builtin,core,native} ../marble-r64/settings-app "$work/"
cp native/marblehook.cpp "$work/native/marblehook.cpp"
cp core/MarbleHookRuntime.java "$work/core/src/cn/syhx/marblehook/core/MarbleHookRuntime.java"
cp core/xposed/XposedBridge.java "$work/core/src/de/robv/android/xposed/XposedBridge.java"
cp core/xposed/XC_MethodHook.java "$work/core/src/de/robv/android/xposed/XC_MethodHook.java"
cp core/xposed/XposedHelpers.java "$work/core/src/de/robv/android/xposed/XposedHelpers.java"
cp core/xposed/XSharedPreferences.java "$work/core/src/de/robv/android/xposed/XSharedPreferences.java"
cp core/xposed/IXposedHookInitPackageResources.java "$work/core/src/de/robv/android/xposed/IXposedHookInitPackageResources.java"
cp core/xposed/XC_InitPackageResources.java "$work/core/src/de/robv/android/xposed/callbacks/XC_InitPackageResources.java"
cp Scope.java "$work/core/src/cn/syhx/marblehook/Scope.java"
cp Scope.java "$work/settings-app/src/cn/syhx/marblehook/Scope.java"
cp BuiltinEntry.java "$work/builtin/src/cn/syhx/marblehook/builtin/BuiltinEntry.java"
cp -r settings-app/. "$work/settings-app/"
sed -i 's/versionCode="63"/versionCode="66"/;s/versionName="r63"/versionName="r66"/' "$work/builtin/AndroidManifest.xml"
bash "$work/build.sh"

echo "==> [2/2] Building wallet-compat.apk (preserving repair276 SE fix + r66 power shortcut fix)"
wallet_work="$work/wallet"
mkdir -p "$wallet_work"
cp -r ../marble-wallet-r63/{src,res,assets,AndroidManifest.xml,build.sh,patch_framework_hex.py} "$wallet_work/"
cp ../marble-repair276/IsolationEntry.java "$wallet_work/src/cn/syhx/tsmcompat/IsolationEntry.java"
cp wallet/PowerShortcutCompat.java "$wallet_work/src/cn/syhx/tsmcompat/PowerShortcutCompat.java"
bash "$wallet_work/build.sh"

mkdir -p out
cp "$work"/out/{libmarblehook.so,marblehook-core.dex,marblehook-builtin.apk,MarbleHookSettings.apk} out/
cp "$wallet_work/wallet-compat.apk" out/wallet-compat.apk
sha256sum out/*
