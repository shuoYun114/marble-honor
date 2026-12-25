#!/usr/bin/env bash
# Offline build script for MarbleHook 设置 (pure Android SDK, no AndroidX/Material/Gradle).
# Usage: ./build_check.sh [output.apk]
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
cd "$SCRIPT_DIR"

OUT_APK="${1:-$SCRIPT_DIR/MarbleHookSettings.apk}"
if [ -z "${ANDROID_JAR:-}" ] || [ ! -f "$ANDROID_JAR" ]; then
    for candidate in \
        /mnt/d/dev_tools/android-sdk/platforms/android-35/android.jar \
        /mnt/d/dev_tools/android-sdk/platforms/android-36/android.jar \
        /mnt/d/dev_tools/android-sdk/platforms/android-34/android.jar; do
        if [ -f "$candidate" ]; then
            ANDROID_JAR="$candidate"
            break
        fi
    done
fi

for tool in aapt2 javac d8 zipalign apksigner keytool python3; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "missing required tool: $tool" >&2
        exit 1
    fi
done
if [ ! -f "$ANDROID_JAR" ]; then
    echo "missing android.jar: $ANDROID_JAR (set ANDROID_JAR=...)" >&2
    exit 1
fi

WORK="$(mktemp -d "$SCRIPT_DIR/.build.XXXXXX")"
trap 'rm -rf "$WORK"' EXIT

echo "==> [1/5] aapt2 compile resources"
mkdir -p "$WORK/res_flat" "$WORK/gen" "$WORK/classes" "$WORK/dex" "$WORK/apk"
mapfile -t RES_FILES < <(find "$SCRIPT_DIR/res" -type f | sort)
aapt2 compile --dir "$SCRIPT_DIR/res" -o "$WORK/res_flat/res.zip"

echo "==> [2/5] aapt2 link"
aapt2 link \
    -I "$ANDROID_JAR" \
    --manifest "$SCRIPT_DIR/AndroidManifest.xml" \
    --min-sdk-version 31 \
    --target-sdk-version 35 \
    --java "$WORK/gen" \
    --auto-add-overlay \
    -o "$WORK/apk/base.apk" \
    "$WORK/res_flat/res.zip"

echo "==> [3/5] javac --release 11"
mapfile -t JAVA_FILES < <(find "$SCRIPT_DIR/src" "$WORK/gen" -name '*.java' | sort)
javac --release 11 -encoding UTF-8 \
    -classpath "$ANDROID_JAR" \
    -d "$WORK/classes" \
    "${JAVA_FILES[@]}"

echo "==> [4/5] d8 -> classes.dex"
mapfile -t CLASS_FILES < <(find "$WORK/classes" -name '*.class' | sort)
d8 --min-api 31 --lib "$ANDROID_JAR" --release \
    --output "$WORK/dex" \
    "${CLASS_FILES[@]}"

# Package dex into APK using only Python stdlib (no zip binary required).
python3 - "$WORK/apk/base.apk" "$WORK/dex/classes.dex" "$WORK/apk/unsigned.apk" <<'PY'
import sys, zipfile
base, dex, out = sys.argv[1], sys.argv[2], sys.argv[3]
with zipfile.ZipFile(base, "r") as zin, zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout:
    for info in zin.infolist():
        if info.filename == "classes.dex":
            continue
        zout.writestr(info, zin.read(info.filename))
    with open(dex, "rb") as f:
        dex_data = f.read()
    dex_info = zipfile.ZipInfo("classes.dex", date_time=(2026, 1, 1, 0, 0, 0))
    dex_info.compress_type = zipfile.ZIP_DEFLATED
    dex_info.external_attr = 0o644 << 16
    zout.writestr(dex_info, dex_data)
PY

zipalign -f 4 "$WORK/apk/unsigned.apk" "$WORK/apk/aligned.apk"

echo "==> [5/5] sign with ephemeral key"
mkdir -p "$WORK/keystore"
KEYSTORE="$WORK/keystore/marble-settings.p12"
KEYSTORE_PASS="marble-settings-$(date +%s)-$$"
keytool -genkeypair \
    -keystore "$KEYSTORE" -storetype PKCS12 \
    -alias marble -keyalg RSA -keysize 3072 -validity 10000 \
    -storepass "$KEYSTORE_PASS" -keypass "$KEYSTORE_PASS" \
    -dname "CN=MarbleHook Settings Dev, O=MarbleHook, C=CN" >/dev/null 2>&1

apksigner sign \
    --ks "$KEYSTORE" --ks-type PKCS12 \
    --ks-key-alias marble \
    --ks-pass "pass:$KEYSTORE_PASS" --key-pass "pass:$KEYSTORE_PASS" \
    --min-sdk-version 31 \
    --v1-signing-enabled false --v2-signing-enabled true \
    --v3-signing-enabled true --v4-signing-enabled false \
    --out "$OUT_APK" "$WORK/apk/aligned.apk"

echo "==> verify: apksigner"
apksigner verify --verbose "$OUT_APK"

echo "==> verify: aapt2 dump badging"
BADGING="$(aapt2 dump badging "$OUT_APK")"
printf '%s\n' "$BADGING"
printf '%s\n' "$BADGING" | grep -q "package: name='cn.syhx.marblehook.settings'"
printf '%s\n' "$BADGING" | grep -q "minSdkVersion:'31'"
printf '%s\n' "$BADGING" | grep -q "targetSdkVersion:'35'"
printf '%s\n' "$BADGING" | grep -q "application-label:'MarbleHook 设置'"
printf '%s\n' "$BADGING" | grep -q "uses-permission: name='android.permission.WRITE_SECURE_SETTINGS'"
printf '%s\n' "$BADGING" | grep -q "launchable-activity: name='cn.syhx.marblehook.settings.MainActivity'"

echo "OK: $OUT_APK"
