"""Reduce screen-off polling in the r63 refresh worker only."""
from hashlib import sha256

SCRIPT = 'system/bin/marble_refresh_sync.sh'
SOURCE = 'fa64f822e85f5c106b138d409bc6226dabb62b825f1a448b853b719f45d8eeb0'


def patch(data):
    if sha256(data).hexdigest() != SOURCE:
        raise ValueError('Unexpected refresh worker')
    # Keep checks aligned with the existing 30-second resync even if the screen changes mid-cycle.
    return data.replace(b'1|3|4) return 1 ;;', b'1|3|4) POLL=$((3 - TICK % 3)); return 1 ;;').replace(
        b'    if [ "$TICK" -ge "$FREQ_NEXT" ] && refresh_due; then',
        b'    POLL=1\n    if [ "$TICK" -ge "$FREQ_NEXT" ] && refresh_due; then').replace(
        b'    TICK=$((TICK + 1))\n    sleep 1\ndone\nfi',
        b'    TICK=$((TICK + POLL))\n    sleep "$POLL"\ndone\nfi')

TARGET = '484e315cbeb4a2ef3a9107d70af36fe7b1b288fc10a6be328ab02454e3eb5275'
