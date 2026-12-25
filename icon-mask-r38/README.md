# r38 adaptive icon mask overlay

`local.marble.port.iconmask` is a static product RRO with priority 90. Its only
mapping is `android:string/config_icon_mask`, replacing the observed platform
path `M0,0h100v100h-100z` with a 100 × 100 rounded rectangle with radius 20.
The target framework has no overlayable blocks, so the manifest omits
`android:targetName` and the overlay relies on the preinstalled product policy.
The intended APK location is `/product/overlay/MarblePortIconMask.apk`.

## Build

Use Python 3, a JDK on `PATH`, and Android SDK packages `platforms;android-36`
and `build-tools;36.0.0`. Set `MARBLE_KEYSTORE`, `MARBLE_KEY_ALIAS`, and
`MARBLE_APK_STORE_PASSWORD` in the environment. If the key uses a separate
password, also set `MARBLE_APK_KEY_PASSWORD`.

From the repository root, run

```sh
python3 icon-mask-r38/build.py --sdk "$ANDROID_SDK_ROOT"
```

The script aligns, signs, and verifies `icon-mask-r38/out/MarblePortIconMask.apk`.
Pass `--output` to set a different destination, or `--keystore` and `--alias`
to override the signing key settings.

To create a dedicated local test key, set `MARBLE_APK_STORE_PASSWORD` in your
shell environment first, then run

```sh
mkdir -p icon-mask-r38/out
export MARBLE_KEYSTORE=icon-mask-r38/out/icon-mask-test.p12
export MARBLE_KEY_ALIAS=icon-mask-test
keytool -genkeypair -storetype PKCS12 -keystore "$MARBLE_KEYSTORE" \
  -alias "$MARBLE_KEY_ALIAS" -storepass:env MARBLE_APK_STORE_PASSWORD \
  -keyalg RSA -keysize 2048 -validity 3650 -dname 'CN=Marble Icon Mask Test'
python3 icon-mask-r38/build.py --sdk "$ANDROID_SDK_ROOT"
```
