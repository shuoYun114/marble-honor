"""Add the AGP boot fallback to r31's inherited r29 product build.prop.

libagp retains runtime refresh control.
"""

from hashlib import sha256

PROP_PATH = 'etc/build.prop'
PROP_SHA256 = '3cde295231e98b5000108d79a8ed0071392d4498f145ed1e4307b5bcfd0a87d4'
PROP_PATCHED_SHA256 = 'b3a6c6705ec86a57cb89eab12f86cbd8338563bd51189379dc9e7c4a7794828d'

_PROPERTY = b'msc.agp.screen_default_freq'


def patch_prop(data: bytes) -> bytes:
    """Append the Settings default of 2 for HnAps, which reads 0 if absent."""
    digest = sha256(data).hexdigest()
    if digest != PROP_SHA256:
        raise ValueError(f'r29 product {PROP_PATH} SHA-256 {digest} does not match {PROP_SHA256}')
    for line in data.splitlines():
        name, separator, _ = line.partition(b'=')
        if separator and name.strip() == _PROPERTY:
            raise ValueError(f'{PROP_PATH} already defines {_PROPERTY.decode()}')
    if not data.endswith(b'\n'):
        raise ValueError(f'{PROP_PATH} must end with a newline before appending the fallback')

    candidate = data + _PROPERTY + b'=2\n'
    digest = sha256(candidate).hexdigest()
    if digest != PROP_PATCHED_SHA256:
        raise ValueError(f'r33 product {PROP_PATH} SHA-256 {digest} does not match {PROP_PATCHED_SHA256}')
    return candidate
