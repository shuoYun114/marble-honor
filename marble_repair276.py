"""r63 fixes for the 24 December device capture."""
from hashlib import sha256
from pathlib import Path
import marble_idle276 as idle

ROOT = Path(__file__).resolve().parent / 'marble-repair276'
PAIR = 'app/MarbleBluetoothPair'
FILES = {
    'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk': 'MarbleHookSettings.apk',
    'system/framework/marblehook/gallery-compat.apk': 'gallery-compat.apk',
    'system/etc/marblehook/modules.d/gallery-compat.json': 'gallery-compat.json',
    'system/framework/marblehook/wallet-compat.apk': 'wallet-compat.apk',
    'system/app/WalletCompat/WalletCompat.apk': 'wallet-compat.apk',
}


def worker(data):
    if sha256(data).hexdigest() != idle.TARGET:
        raise ValueError('Expected idle276 worker')
    start = data.index(b'marble_restore_data_card()')
    end = data.index(b'\nmarble_restore_data_card\n', start)
    body = data[start:end].replace(b'0|1) ;; *) return ;;', b'0|1) ;; *) return 1 ;;').replace(
        b'0|*[!0-9]*) return ;;', b'0|*[!0-9]*) return 1 ;;').replace(
        b'    [ "$ready:$loaded:$default_data" = "1:1:-1" ] || return 0', b'''    [ "$ready:$loaded:$default_data" = "1:1:-1" ] || return 1
    [ "$(settings get global multi_sim_data_call)" = null ] || return 0''')
    return data[:start] + body + b'''
# Allow the SIMs and the primary-slot setting to arrive after boot_completed.
(
    for delay in 0 5 10 20 30 60; do
        sleep "$delay"
        marble_restore_data_card && break
    done
) &
''' + data[end + len(b'\nmarble_restore_data_card\n'):]

PINS = {'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk': '0fb89c0dbe701ae0784dd0af5b4d300546513e4d256804608249b76491b52fdb',
    'system/framework/marblehook/gallery-compat.apk': '1c8291f43b9079ad0fee2817a381855131f0d784d62fedc6ae825a7ac0a69d73',
    'system/etc/marblehook/modules.d/gallery-compat.json': '9fc5bf84555ebefe694d76a85ca27d2cf05a2366fbddcd744b9c19bdcf4fed6e',
    'system/framework/marblehook/wallet-compat.apk': '518c5c6f2e889eb340f6b43b697f7b581060300a5a31e00e41353034e6b4476e',
    'system/app/WalletCompat/WalletCompat.apk': '518c5c6f2e889eb340f6b43b697f7b581060300a5a31e00e41353034e6b4476e',
    'system/bin/marble_refresh_sync.sh': '27bda6d0930a0fd3a658ed7c5d0a4e6044aaf5f03f07d63febaeeda288704420'}
