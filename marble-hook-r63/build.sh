#!/usr/bin/env bash
# Build all MarbleHook r63 artifacts. Run from anywhere; paths are relative to repo root.
set -euo pipefail

SCRIPT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")" && pwd)"
REPO_ROOT="$(cd "$SCRIPT_DIR/.." && pwd)"
cd "$REPO_ROOT"

TOOLS="$REPO_ROOT/.tools"
NDK_BIN="$TOOLS/android-ndk-r27c/toolchains/llvm/prebuilt/linux-x86_64/bin"
CC="$NDK_BIN/aarch64-linux-android35-clang"
CXX="$NDK_BIN/aarch64-linux-android35-clang++"

LSPLANT_DIR="$TOOLS/lsplant-6.4/extracted/prefab/modules/lsplant"
LSPLANT_INC="$LSPLANT_DIR/include"
LSPLANT_LIB="$LSPLANT_DIR/libs/android.arm64-v8a"

DOBBY_DIR="$TOOLS/dobby-1.2/extracted/prefab/modules/dobby"
DOBBY_INC="$DOBBY_DIR/include"
DOBBY_LIB="$DOBBY_DIR/libs/android.arm64-v8a/libdobby.a"

XDL_SRC="$TOOLS/LSPlant/test/src/main/jni/external/xDL/xdl/src/main/cpp"

ANDROID_JAR="${ANDROID_JAR:-/mnt/d/dev_tools/android-sdk/platforms/android-35/android.jar}"
# Keep an explicit ANDROID_JAR valid after the settings helper changes directory.
case "$ANDROID_JAR" in
    /*) ;;
    *) ANDROID_JAR="$REPO_ROOT/$ANDROID_JAR" ;;
esac

MODULE_DIR="$SCRIPT_DIR"
NATIVE_SRC="$MODULE_DIR/native"
CORE_SRC="$MODULE_DIR/core/src"
BUILTIN_SRC="$MODULE_DIR/builtin/src"
BUILTIN_MANIFEST="$MODULE_DIR/builtin/AndroidManifest.xml"
SETTINGS_APP_DIR="$MODULE_DIR/settings-app"
OUT="$MODULE_DIR/out"
# Keep the work/staging directory on the same filesystem as OUT so the final
# replacement of OUT can be an atomic rename.
WORK="$(mktemp -d "$MODULE_DIR/.build.XXXXXX")"
STAGE="$WORK/out"
# Always pass the absolute staged path to the helper so it never overwrites
# settings-app/MarbleHookSettings.apk and OUT is not touched until verification.
trap 'rm -rf "$WORK"' EXIT

for tool in "$CC" "$CXX" javac jar d8 aapt2 keytool apksigner zipalign \
            dexdump readelf unzip sha256sum python3; do
    if ! command -v "$tool" >/dev/null 2>&1; then
        echo "missing required tool: $tool" >&2
        exit 1
    fi
done
REQUIRED_INPUTS=(
    "$ANDROID_JAR"
    "$LSPLANT_INC/lsplant.hpp" "$LSPLANT_LIB/liblsplant.so"
    "$DOBBY_INC/dobby.h" "$DOBBY_LIB"
    "$XDL_SRC/include/xdl.h" "$XDL_SRC/xdl.c"
    "$XDL_SRC/xdl_iterate.c" "$XDL_SRC/xdl_linker.c"
    "$XDL_SRC/xdl_lzma.c" "$XDL_SRC/xdl_util.c"
    "$NATIVE_SRC/marblehook.cpp" "$NATIVE_SRC/xdl_prefix.c"
    "$BUILTIN_MANIFEST"
    "$SETTINGS_APP_DIR/build_check.sh" "$SETTINGS_APP_DIR/AndroidManifest.xml"
)
for p in "${REQUIRED_INPUTS[@]}"; do
    if [ ! -e "$p" ]; then
        echo "missing required input: $p" >&2
        exit 1
    fi
done
for src in "$CORE_SRC" "$BUILTIN_SRC"; do
    if [ ! -d "$src" ] || [ -z "$(find "$src" -name '*.java' -print -quit)" ]; then
        echo "missing java sources in: $src" >&2
        exit 1
    fi
done

mkdir -p "$STAGE" "$WORK/native" "$WORK/core/classes" "$WORK/builtin/classes" "$WORK/builtin/res"

echo "==> [1/6] Compiling native (arm64-v8a)"
NATIVE_OBJ="$WORK/native"
CFLAGS=(-std=c11 -O2 -fPIC -fvisibility=hidden
        -I"$XDL_SRC/include" -I"$XDL_SRC")
CXXFLAGS=(-std=c++20 -O2 -fPIC -fvisibility=hidden
          -I"$LSPLANT_INC" -I"$DOBBY_INC" -I"$XDL_SRC/include")

# xdl.c is pulled in by native/xdl_prefix.c via #include "xdl.c" -- never compile it twice.
"$CC" "${CFLAGS[@]}" -c "$NATIVE_SRC/xdl_prefix.c" -o "$NATIVE_OBJ/xdl_prefix.o"
for f in xdl_iterate xdl_linker xdl_lzma xdl_util; do
    "$CC" "${CFLAGS[@]}" -c "$XDL_SRC/$f.c" -o "$NATIVE_OBJ/$f.o"
done
"$CXX" "${CXXFLAGS[@]}" -c "$NATIVE_SRC/marblehook.cpp" -o "$NATIVE_OBJ/marblehook.o"

"$CXX" -O2 -fPIC -shared -fvisibility=hidden \
    -static-libstdc++ -Wl,--exclude-libs,ALL \
    -Wl,-soname,libmarblehook.so -Wl,-z,max-page-size=16384 \
    "$NATIVE_OBJ"/*.o \
    "$DOBBY_LIB" \
    -L"$LSPLANT_LIB" \
    -llsplant -llog -ldl -lz -lm \
    -o "$STAGE/libmarblehook.so"

cp -f "$LSPLANT_LIB/liblsplant.so" "$STAGE/liblsplant.so"

echo "==> [2/6] Compiling core -> marblehook-core.dex"
mapfile -t CORE_JAVA < <(find "$CORE_SRC" -name '*.java' | sort)
javac --release 11 -encoding UTF-8 -classpath "$ANDROID_JAR" \
    -d "$WORK/core/classes" "${CORE_JAVA[@]}"
jar --create --file "$WORK/core/core-classes.jar" -C "$WORK/core/classes" .

mkdir -p "$WORK/core/dex"
d8 --min-api 30 --lib "$ANDROID_JAR" --output "$WORK/core/dex" \
    $(find "$WORK/core/classes" -name '*.class' | sort)
mv -f "$WORK/core/dex/classes.dex" "$STAGE/marblehook-core.dex"

echo "==> [3/6] Compiling builtin -> classes.dex"
mapfile -t BUILTIN_JAVA < <(find "$BUILTIN_SRC" -name '*.java' | sort)
javac --release 11 -encoding UTF-8 \
    -classpath "$ANDROID_JAR:$WORK/core/classes" \
    -d "$WORK/builtin/classes" "${BUILTIN_JAVA[@]}"

mkdir -p "$WORK/builtin/dex"
d8 --min-api 30 --lib "$ANDROID_JAR" --classpath "$WORK/core/classes" \
    --output "$WORK/builtin/dex" \
    $(find "$WORK/builtin/classes" -name '*.class' | sort)
BUILTIN_DEX="$WORK/builtin/dex/classes.dex"

echo "==> [4/6] Packaging & signing marblehook-builtin.apk"
AAPT2_LINK_ARGS=(link -I "$ANDROID_JAR" --manifest "$BUILTIN_MANIFEST")
# The manifest already declares minSdk/targetSdk; pass them for older aapt2 builds too.
AAPT2_LINK_ARGS+=(--min-sdk-version 30 --target-sdk-version 35)
aapt2 "${AAPT2_LINK_ARGS[@]}" -o "$WORK/builtin/base.apk"

# Inject classes.dex into the unaligned APK without relying on `zip`.
# classes.dex is stored with a fixed timestamp for reproducibility.
python3 - "$WORK/builtin/base.apk" "$BUILTIN_DEX" "$WORK/builtin/unsigned.apk" <<'PY'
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

zipalign -f 4 "$WORK/builtin/unsigned.apk" "$WORK/builtin/aligned.apk"

# Ephemeral RSA-3072 PKCS12 keystore so no signing secret can ever leak into git.
KEYSTORE_DIR="$WORK/builtin/keystore"
KEYSTORE="$KEYSTORE_DIR/marble-dev.p12"
mkdir -p "$KEYSTORE_DIR"
KEYSTORE_PASS="marble-r63-$(date +%s)-$$"
keytool -genkeypair -v \
    -keystore "$KEYSTORE" -storetype PKCS12 \
    -alias marble -keyalg RSA -keysize 3072 -validity 10000 \
    -storepass "$KEYSTORE_PASS" -keypass "$KEYSTORE_PASS" \
    -dname "CN=MarbleHook Builtin Dev, O=MarbleHook, C=CN" >/dev/null 2>&1

apksigner sign \
    --ks "$KEYSTORE" --ks-type PKCS12 \
    --ks-key-alias marble --ks-pass "pass:$KEYSTORE_PASS" --key-pass "pass:$KEYSTORE_PASS" \
    --min-sdk-version 30 \
    --v1-signing-enabled false --v2-signing-enabled true \
    --v3-signing-enabled true --v4-signing-enabled false \
    --out "$STAGE/marblehook-builtin.apk" "$WORK/builtin/aligned.apk"
rm -rf "$KEYSTORE_DIR"

echo "==> [5/6] Building MarbleHook Settings companion app"
# The helper validates apksigner and aapt2 badging; output stays in STAGE so any
# failure leaves the previous OUT untouched.
ANDROID_JAR="$ANDROID_JAR" bash "$SETTINGS_APP_DIR/build_check.sh" "$STAGE/MarbleHookSettings.apk"

echo "==> [6/6] Verifying all 5 artifacts"
echo "--- readelf -d libmarblehook.so"
readelf -d "$STAGE/libmarblehook.so"
NEEDED_OUT="$(readelf -d "$STAGE/libmarblehook.so")"
if printf '%s\n' "$NEEDED_OUT" | grep -q 'libc++_shared'; then
    echo "forbidden dependency: libc++_shared.so must not appear in DT_NEEDED" >&2
    exit 1
fi
ALLOWED_NEEDED=" liblsplant.so liblog.so libdl.so libz.so libm.so libc.so "
mapfile -t NEEDED_LIBS < <(printf '%s\n' "$NEEDED_OUT" | awk '/\(NEEDED\)/ { if (match($0, /\[[^]]+\]/)) print substr($0, RSTART + 1, RLENGTH - 2) }')
if [ "${#NEEDED_LIBS[@]}" -eq 0 ]; then
    echo "no DT_NEEDED entries found in libmarblehook.so" >&2
    exit 1
fi
for lib in "${NEEDED_LIBS[@]}"; do
    case "$ALLOWED_NEEDED" in
        *" $lib "*) ;;
        *)
            echo "unexpected DT_NEEDED entry: $lib" >&2
            exit 1
            ;;
    esac
done
echo "    ok: DT_NEEDED whitelist verified (${#NEEDED_LIBS[@]} entries)"
echo "--- readelf -lW libmarblehook.so (PT_LOAD alignments)"
readelf -lW "$STAGE/libmarblehook.so" | grep -E 'LOAD|GNU_RELRO'
echo "--- dexdump -c marblehook-core.dex"
dexdump -c "$STAGE/marblehook-core.dex" >/dev/null
echo "    ok: marblehook-core.dex structure verified"
echo "--- dexdump -c marblehook-builtin.apk (classes.dex)"
unzip -p "$STAGE/marblehook-builtin.apk" classes.dex > "$WORK/builtin/extracted-classes.dex"
dexdump -c "$WORK/builtin/extracted-classes.dex" >/dev/null
echo "    ok: marblehook-builtin.apk classes.dex structure verified"
echo "--- apksigner verify marblehook-builtin.apk"
apksigner verify --verbose "$STAGE/marblehook-builtin.apk"
echo "--- zipalign -c 4 marblehook-builtin.apk"
zipalign -c 4 "$STAGE/marblehook-builtin.apk"
echo "    ok: zipalign 4-byte aligned"
echo "--- sha256sum + sizes"
for f in libmarblehook.so liblsplant.so marblehook-core.dex marblehook-builtin.apk MarbleHookSettings.apk; do
    path="$STAGE/$f"
    if [ ! -s "$path" ]; then
        echo "artifact missing or empty: $path" >&2
        exit 1
    fi
    printf '%s  %s  (%s bytes)\n' "$(sha256sum "$path" | awk '{print $1}')" "$path" "$(stat -c %s "$path")"
done
echo "==> Verification passed; atomically replacing $OUT"
if [ -e "$OUT" ] || [ -L "$OUT" ]; then
    # Atomically swap the verified staging dir with the previous out/ in one renameat2 call.
    python3 - "$STAGE" "$OUT" <<'PY2'
import ctypes, os, sys
stage, out = sys.argv[1], sys.argv[2]
libc = ctypes.CDLL(None, use_errno=True)
AT_FDCWD = -100
RENAME_EXCHANGE = 2
if libc.renameat2(AT_FDCWD, os.fsencode(stage), AT_FDCWD, os.fsencode(out), RENAME_EXCHANGE) != 0:
    err = ctypes.get_errno()
    print(f"renameat2(RENAME_EXCHANGE) failed: {os.strerror(err)}", file=sys.stderr)
    sys.exit(1)
PY2
    # The old out/ now lives at $STAGE and is removed by the EXIT trap with $WORK.
else
    mv -T "$STAGE" "$OUT"
fi
echo "==> All artifacts built successfully."
