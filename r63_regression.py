"""Replay the exact historical inputs used by the version tests, without a DSU ZIP."""
from pathlib import Path
from unittest.mock import patch

from inspect_marble_version import identify
from marble_data276 import RC, SCRIPT
import marble_honor276 as honor
from marble_image import Image
import marble_r64 as r64

FIXTURES = r64.ASSETS / 'fixtures'


def historical_version(*, before_honor=False):
    # All 47 inputs were compared with the original ZIPs before retirement.
    # Only the two workers and (for repair276) three vendor files differed.
    changed = {path: FIXTURES/'data276'/Path(path).name for path in (SCRIPT, RC)}
    if before_honor:
        changed.update({path: FIXTURES/'honor276'/path for path in honor.SOURCE})
    original = Image.dump

    def replay(image, path, option='--cat'):
        if path in changed:
            return changed[path].read_bytes()
        return original(image, path, option)

    with patch.object(Image, 'dump', replay):
        return identify(r64.BASE)
