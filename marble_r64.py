"""r64 on the 5.10.276 host. Inputs are the verified data276 images."""
from hashlib import sha1, sha256
from pathlib import Path
from struct import pack_into
from zlib import adler32

from r46_jar import replace_stored_dex
from marble_data276 import SCRIPT, RC, PINS as DATA_PINS
from marble_touch_r61 import PATH as MAGIC, TARGET as MAGIC_SOURCE

ROOT = Path(__file__).resolve().parent
BASE = ROOT / '.r64-evidence/bases/data276'
BASE_RECORD = BASE / 'data-readback.json'
BASE_RECORD_SHA = 'd68d7c72b6336d47db36dd92bbafb5d92f8bb1ca562f6b93cc87b6e74370f6c5'
OUT = ROOT / 'linux-dsu/r64-marble'
NAME = 'Marble_MagicOS11_DSU-r64-marble-trial.zip'
ASSETS = ROOT / 'marble-r64'
RELEASE = 'r64-marble'


def freezer(jar):
    if sha256(jar).hexdigest() != MAGIC_SOURCE:
        raise ValueError('Expected data276 services-magic.jar')

    def edit(source):
        dex = bytearray(source)
        # AwareAppFreezeMng.handleToFreezeInner, in place of its debug-only log.
        # checkService("Binder.Pged") once per scene, never per candidate PID.
        # A null result goes to the original return at pc 0044 before isFreeze is set.
        guard = bytes.fromhex('1a02 e240 7110 000b 0200 0c02 3802 2f00 2820')
        dex[0x76728a:0x7672da] = guard.ljust(0x50, b'\0')
        # HnFrozenAppService.checkWaitingBinder already holds the reentrant lock.
        # If PG appeared after boot, use its own death recipient and test the field
        # again before continuing to the original waiting-Binder notification.
        dex[0x56c1d2:0x56c1e0] = bytes.fromhex('7010 a721 0400 5441 c50d 3901 0600')
        # Non-blocking lookup. Next scene can retry, no periodic reconnect loop.
        dex[0x56baa4:0x56baa6] = bytes.fromhex('000b')
        dex[0x56bac0:0x56bac6] = dex[0x56bada:0x56bae0] = bytes(6)
        dex[12:32] = sha1(dex[32:]).digest()
        pack_into('<I', dex, 8, adler32(dex[12:]))
        return bytes(dex)

    return replace_stored_dex(jar, 'classes.dex', edit)


# DisplayPowerController, ApsAGPAdapter and BatteryService in the pinned ROM
# publish these properties. Keep retries local to the corresponding worker.
EVENTS = b'''
service marble_boot_defaults /system/bin/sh /system/bin/marble_refresh_sync.sh boot
    class late_start
    user root
    group root system
    disabled
    oneshot
    seclabel u:r:shell:s0

on property:sys.boot_completed=1
    start marble_boot_defaults

on property:debug.tracing.screen_state=2 && property:sys.boot_completed=1
    start marble_refresh_sync

on property:persist.sys.hn_screen_freq=* && property:sys.boot_completed=1
    restart marble_refresh_sync

on property:init.svc.surfaceflinger=running && property:sys.boot_completed=1
    restart marble_refresh_sync

on property:debug.tracing.plug_type=1 && property:sys.boot_completed=1
    start marble_charge_sync

on property:debug.tracing.plug_type=2 && property:sys.boot_completed=1
    start marble_charge_sync
'''


def workers(path, data):
    if sha256(data).hexdigest() != DATA_PINS[path]:
        raise ValueError(path)
    if path == RC:
        return data.replace(b'    disabled\n    seclabel', b'    disabled\n    oneshot\n    seclabel') + EVENTS

    text = data.decode().replace('sleep 2\n\nif [ "${1-}" = charge ]; then',
                                 'if [ "${1-}" = charge ]; then')
    # Don't lose a plug transition while waiting for the clear broadcast.
    text = text.replace('        if sync_charge; then', '''        if sync_charge; then
            if [ "$PLUG" = 0 ] && [ "$(getprop debug.tracing.plug_type)" = 0 ]; then
                exit 0
            fi''')
    # Debug transaction 1035 leaves this SurfaceFlinger in a mode override.
    # Submit the range through DisplayModeDirector for all four modes, so the
    # user can go from a fixed mode back to adaptive without a reboot.
    start = text.index('    case "$CUR_FREQ" in')
    end = text.index('    refresh_step || return 1', start)
    text = text[:start] + '''    case "$CUR_FREQ" in
        0) MIN=60.0;  PEAK=60.0 ;;
        3) MIN=90.0;  PEAK=90.0 ;;
        1) MIN=120.0; PEAK=120.0 ;;
        2) MIN=60.0;  PEAK=120.0 ;;
        *) return 1 ;;
    esac
    [ "$FREQ_USER/$CUR_FREQ" = "$LAST_FREQ" ] && return 0
    LAST_FREQ=""
''' + text[end:]
    # Keep the boot-only defaults separate from screen and mode events.
    start = text.index('marble_ai_init() {')
    end = text.index('while true; do', start)
    ai = text[start:end]
    text = text[:start] + text[end:]
    start = text.index('# r45 ')
    end = text.index('# 仅在换用户', start)
    defaults = text[start:end]
    text = text[:start] + text[end:]
    text = text.replace('case "${1-}" in\n    ""|charge)',
                        'if [ "${1-}" = boot ]; then\n' + ai + defaults + 'exit 0\nfi\n\ncase "${1-}" in\n    ""|charge)')
    text = text.replace('    sleep 1\ndone\n\n# 仅在换用户',
                        '    case "$(getprop debug.tracing.screen_state)" in 1|3|4) exit 0 ;; esac\n'
                        '    sleep 1\ndone\n\n# 仅在换用户')
    return (text[:text.index('FREQ_NEXT=0\n')] + '''FREQ_DELAY=2
while true; do
    if sync_refresh; then
        FREQ_DELAY=2
        case "$(getprop debug.tracing.screen_state)" in
            1|3|4) exit 0 ;;
        esac
        # Owner mode changes trigger init. Keep a fallback for secondary users
        # and firmware builds without the Honor property observer.
        case "$FREQ_USER/$(getprop persist.sys.hn_screen_freq)" in
            0/[0-3]) sleep 5 ;;
            *) sleep 1 ;;
        esac
    else
        case "$(getprop debug.tracing.screen_state)" in
            1|3|4) exit 0 ;;
        esac
        sleep "$FREQ_DELAY"
        [ "$FREQ_DELAY" -ge 8 ] || FREQ_DELAY=$((FREQ_DELAY * 2))
    fi
done
fi
''').encode()


def display_properties(data):
    from marble_perf276 import TARGET
    if sha256(data).hexdigest() != TARGET['build.prop']:
        raise ValueError('Unexpected data276 vendor properties')
    return data.replace(b'debug.sf.set_idle_timer_ms=0\n', b'debug.sf.set_idle_timer_ms=1000\n')


PINS = {
    SCRIPT: '6645ebf2ef3e1f43fef3de76efba88df37542b0e2eb80477bd9626f6f452861e',
    RC: 'fe67167653610a271c0c4189432487043445c8224bf5a920b55bdd8cfae607ed',
    MAGIC: '8a09508ad4fee1d681be71022fcbb1007c05ab7bb6b0ce34d10b1b5d8519b511',
    'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk': '0d0427197db9c0b8aece0b97f4cc9e574449a14e07eee2227b469d372993dced',
    'system/framework/marblehook/gallery-compat.apk': '0e2fef56e0d89ed25d2972b218e7ff065743f14056f31560bcd248ec9a3b0f77',
    'system/framework/marblehook/marblehook-builtin.apk': '9ff1e0417a991ec214f3fc0d09f90045c1c0debdbeebbddcb7cb99c5af79a3fd',
    'system/framework/marblehook/marblehook-core.dex': '3712d9da2647e297fa0f95c7a59e9cb78beff8fbf682f88d3f09d2dbabc70a64',
}
VENDOR = {'build.prop': '48b92b672e0d1b86b0e717e966deb0d41ebaa1604d06a6b43a5b4d0005eec76e'}


def system_payload(path, original):
    if path == MAGIC:
        return freezer(original)
    if path in DATA_PINS:
        return workers(path, original)
    return (ASSETS/'out'/Path(path).name).read_bytes()
