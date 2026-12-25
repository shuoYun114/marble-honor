#!/bin/bash
set -eu
cd "$(dirname "$0")"
android=/mnt/d/dev_tools/android-sdk/platforms/android-34/android.jar
work=$(mktemp -d)
trap 'rm -rf "$work"' EXIT
javac --release 8 -classpath "$android" -d "$work" Check.java Report.java
d8 --min-api 33 --lib "$android" --output "$work" "$work"/cn/syhx/marblecheck/*.class
aapt2 link -I "$android" --manifest AndroidManifest.xml -o "$work/base.apk"
# Keep a complete independently installable diagnostic package alongside the base APK.
sed -e 's/cn.syhx.marblecheck/cn.syhx.marblecheck.se276/g' \
    -e 's/android:name=".Check"/android:name="cn.syhx.marblecheck.Check"/' \
    -e 's/互传与 NFC 检查/互传与 NFC 检查 276/' AndroidManifest.xml > "$work/se276-manifest.xml"
aapt2 link -I "$android" --manifest "$work/se276-manifest.xml" -o "$work/se276.apk"
jar uf "$work/base.apk" -C "$work" classes.dex
zipalign -f 4 "$work/base.apk" "$work/aligned.apk"
jar uf "$work/se276.apk" -C "$work" classes.dex
zipalign -f 4 "$work/se276.apk" "$work/se276-aligned.apk"
keytool -genkeypair -keystore "$work/check.p12" -storepass localcheck -alias check -keyalg RSA -validity 3650 -dname CN=MarbleCheck
apksigner sign --ks "$work/check.p12" --ks-pass pass:localcheck --v4-signing-enabled false --out "$work/check.apk" "$work/aligned.apk"
apksigner verify "$work/check.apk"
apksigner sign --ks "$work/check.p12" --ks-pass pass:localcheck --v4-signing-enabled false --out "$work/check276.apk" "$work/se276-aligned.apk"
apksigner verify "$work/check276.apk"
mv "$work/check.apk" MarbleCheck.apk
mv "$work/check276.apk" MarbleCheck276.apk
for apk in MarbleCheck.apk MarbleCheck276.apk; do
    activity=$(aapt dump badging "$apk" | sed -n "s/^launchable-activity: name='\([^']*\)'.*/\1/p")
    test -n "$activity"
    dexdump "$apk" > "$work/classes.txt"
    grep -F "Class descriptor  : 'L${activity//.//};'" "$work/classes.txt"
done
