"""r65 on the 5.10.276 host, composed from the verified data276 images."""
from hashlib import sha256
from pathlib import Path

import marble_r64 as base
from marble_r64 import BASE, BASE_RECORD, BASE_RECORD_SHA, ROOT, RC, SCRIPT, MAGIC, VENDOR, display_properties
from stage_r45_system import _replace_once

RELEASE = 'r65-marble'
OUT = ROOT / 'linux-dsu' / RELEASE
NAME = f'Marble_MagicOS11_DSU-{RELEASE}-trial.zip'
ASSETS = ROOT / 'marble-r65'


def workers(path, data):
    original = base.workers(path, data)
    if sha256(original).hexdigest() != base.PINS[path]:
        raise ValueError('r64 input differs: ' + path)
    if path == RC:
        # BatteryService publishes the plug type at each transition. Restart the
        # oneshot on unplug even when the previous instance is sleeping.
        start = original.index(b'on property:debug.tracing.plug_type=1')
        return original[:start] + b'''on property:debug.tracing.plug_type=* && property:sys.boot_completed=1
    restart marble_charge_sync
'''
    # Keep the initial negotiation checks and 2/4/8 second failure backoff.
    # Once settled, send one notification per successful fast-charge sample.
    original = _replace_once(original, b'[ $((TICK % 6)) -eq 0 ]',
                             b'[ "$TICK" -ge 6 ]', path)
    original = original.replace(b'CHARGE_ATTEMPT=""\nLAST_PLUG=""\n', b'')
    start = original.index('        # 广播失败时'.encode())
    original = original[:start] + original[original.index(b'        LAST_CHARGE=""', start):]
    start = original.index(b'CHARGE_NEXT=0\n')
    end = original.index(b'done\nelse\nwhile true; do', start)
    return original[:start] + b'''CHARGE_DELAY=2
while true; do
    PLUG=$(getprop debug.tracing.plug_type 2>/dev/null) || PLUG=""
    PLUG=${PLUG%"$CR"}
    if sync_charge; then
        if [ "$PLUG" = 0 ] && [ "$(getprop debug.tracing.plug_type)" = 0 ]; then
            exit 0
        fi
        CHARGE_DELAY=2
        if [ "$TICK" -ge 6 ] && { [ "$PLUG" = 1 ] || [ "$PLUG" = 2 ]; }; then
            WAIT=10
        else
            WAIT=2
        fi
    else
        WAIT=$CHARGE_DELAY
        [ "$CHARGE_DELAY" -ge 8 ] || CHARGE_DELAY=$((CHARGE_DELAY * 2))
    fi
    TICK=$((TICK + WAIT))
    sleep "$WAIT"
''' + original[end:]


def system_payload(path, original):
    if path in (SCRIPT, RC):
        return workers(path, original)
    if path.endswith(('/MarbleHookSettings.apk', '/marblehook-builtin.apk')):
        return (ASSETS / 'out' / Path(path).name).read_bytes()
    return base.system_payload(path, original)


PINS = base.PINS | {
    SCRIPT: 'd45a8f7e1ff814986bef49b27d8d6a100469ed505282dcec6dd32507294fdcb9',
    RC: '6c89948ba1241d383c211e811043ff8ab28027bce701872b3c9e6e3753d06b67',
    'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk':
        'd365fa800188c0d9a8b1a7116c9fe78c5b75bed0944743104ce17443b39e165e',
    'system/framework/marblehook/marblehook-builtin.apk':
        'a1ddcc9a6072d8384430a06f8dad2ba687c25abeffc1d0a5ab2d69de601891a1',
}
