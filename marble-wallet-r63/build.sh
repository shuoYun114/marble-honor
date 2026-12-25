#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
src=/mnt/d/system/MiCardCompatFresh
api=$src/hook/tsm-shared-uid-compat/app/libs/xposed-api-82.jar
android=${ANDROID_JAR:-/mnt/d/dev_tools/android-sdk/platforms/android-34/android.jar}
framework=$src/extracted/system_ext_a/framework/miui-framework.jar
cloud=$src/module/syhx_wallet_restore/system/system_ext/priv-app/RtMiCloudSDK/RtMiCloudSDK.apk
work=$(mktemp -d "$PWD/.build.XXXXXX")
trap 'rm -rf "$work"' EXIT
export TMPDIR="$work" TZ=UTC
mkdir "$work"/{classes,dex}
sha256sum -c <<SUM
f48c635f1c7469fdec0e00ad2ea0b7a6b2f5b55065784a35b7ca3a84615e8e25  $api
d137241933ba43c1bca7a57d14f04b4b93e2720da907898e016b23b0adb4b4ec  $framework
e45a698ec842bdc27bc62041141638d15ad20b599d17c43001fcc16b7d9336fd  $cloud
SUM
javac --release 8 -encoding UTF-8 -classpath "$android:$api" -d "$work/classes" $(find src -name '*.java' | sort)
d8 --min-api 29 --lib "$android" --classpath "$api" --output "$work/dex" $(find "$work/classes" -name '*.class' | sort)
python3 -B patch_framework_hex.py "$framework" "$work/dex/classes2.dex"
unzip -p "$cloud" classes.dex > "$work/dex/classes3.dex"
aapt2 compile --dir res -o "$work/res.zip"
aapt2 link -I "$android" --manifest AndroidManifest.xml -A assets -o "$work/base.apk" "$work/res.zip"
python3 -B - "$work" <<'PY'
import sys, zipfile
from pathlib import Path
root = Path(sys.argv[1])
with zipfile.ZipFile(root / "base.apk", "a") as apk:
    for dex in sorted((root / "dex").glob("*.dex")):
        apk.writestr(zipfile.ZipInfo(dex.name), dex.read_bytes(), zipfile.ZIP_DEFLATED)
PY
zipalign -f 4 "$work/base.apk" "$work/aligned.apk"
apksigner sign --ks "$src/hook/wallet-all-in-one/local-build.p12" --ks-key-alias syhx \
    --ks-pass pass:local-build-only --v4-signing-enabled false --out "$work/signed.apk" "$work/aligned.apk"
apksigner verify "$work/signed.apk"
zipalign -c 4 "$work/signed.apk"
mv "$work/signed.apk" wallet-compat.apk
sha256sum wallet-compat.apk
