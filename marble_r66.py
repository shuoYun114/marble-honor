"""r66 on the 5.10.276 host: restore physical 120/90Hz sync, fix power double-click wallet shortcut, and add generic 3rd-party Xposed module loading."""
from hashlib import sha256
from pathlib import Path

import marble_r65 as base
from marble_r64 import BASE, BASE_RECORD, BASE_RECORD_SHA, ROOT, RC, SCRIPT, MAGIC, VENDOR, display_properties
from stage_r45_system import _replace_once

RELEASE = 'r66-marble'
OUT = ROOT / 'linux-dsu' / RELEASE
NAME = f'Marble_MagicOS11_DSU-{RELEASE}-trial.zip'
ASSETS = ROOT / 'marble-r66'

LIB_HOOK = 'system/lib64/libmarblehook.so'
CORE_DEX = 'system/framework/marblehook/marblehook-core.dex'
BUILTIN_APK = 'system/framework/marblehook/marblehook-builtin.apk'
SETTINGS_APK = 'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk'
WALLET_HOOK = 'system/framework/marblehook/wallet-compat.apk'
WALLET_APP = 'system/app/WalletCompat/WalletCompat.apk'


def workers(path, data):
    original = base.workers(path, data)
    if sha256(original).hexdigest() != base.PINS[path]:
        raise ValueError('r65 input differs: ' + path)
    if path == RC:
        return original
    # Restore SurfaceFlinger transaction 1035 so Honor's SurfaceFlinger actually
    # leaves 60Hz boot mode (DisplayModeDirector alone is ignored by Honor SF on marble),
    # while keeping r64/r65 event-driven wake, screen-off exit, and 10s charge polling.
    old_block = b'''    case "$CUR_FREQ" in
        0) MIN=60.0;  PEAK=60.0 ;;
        3) MIN=90.0;  PEAK=90.0 ;;
        1) MIN=120.0; PEAK=120.0 ;;
        2) MIN=60.0;  PEAK=120.0 ;;
        *) return 1 ;;
    esac
    [ "$FREQ_USER/$CUR_FREQ" = "$LAST_FREQ" ] && return 0
    LAST_FREQ=""
'''
    new_block = b'''    case "$CUR_FREQ" in
        0) MODE=0; MIN=60.0;  PEAK=60.0 ;;
        3) MODE=2; MIN=90.0;  PEAK=90.0 ;;
        1) MODE=1; MIN=120.0; PEAK=120.0 ;;
        2) MODE=1; MIN=60.0;  PEAK=120.0 ;;
        *) return 1 ;;
    esac
    [ "$FREQ_USER/$CUR_FREQ" = "$LAST_FREQ" ] && return 0
    STILL_USER=$(cmd activity get-current-user 2>/dev/null) || return 1
    [ "${STILL_USER%"$CR"}" = "$FREQ_USER" ] || return 1
    LAST_FREQ=""
    REPLY=$(service call SurfaceFlinger 1035 i32 "$MODE" 2>/dev/null) || return 1
    [ "${REPLY%"$CR"}" = 'Result: Parcel(NULL)' ] || return 1
'''
    return _replace_once(original, old_block, new_block, path)


def system_payload(path, original):
    if path in (SCRIPT, RC):
        return workers(path, original)
    if path in (LIB_HOOK, CORE_DEX, BUILTIN_APK, SETTINGS_APK):
        return (ASSETS / 'out' / Path(path).name).read_bytes()
    if path in (WALLET_HOOK, WALLET_APP):
        return (ASSETS / 'out/wallet-compat.apk').read_bytes()
    return base.system_payload(path, original)


PINS = base.PINS | {
    SCRIPT: '3adbd6fb296496b5a443799f74f5e3bc3d31c0be00edba34726e8cf3574d44c0',
    LIB_HOOK: '5316046bf028861b57af91207c0c3e59e752460463922cf78ab98320206db197',
    CORE_DEX: 'd75f155f11ebbe61e16994ba26f24b5be857c90bd813ba4c331909ef0775df87',
    BUILTIN_APK: 'a6d4de3b6cb2be58f5beffbb05e89352a365c396364abb09b0e32fb47830e9e9',
    SETTINGS_APK: 'e1295611cb9ebd5b8d4d710be6d27b20c88d356a0b441e186319fbd33d118850',
    WALLET_HOOK: 'e8b2edf9b190d0147ddcc7e53b780f94a1fec3519d346170e30ebceedc50ba46',
    WALLET_APP: 'e8b2edf9b190d0147ddcc7e53b780f94a1fec3519d346170e30ebceedc50ba46',
}
