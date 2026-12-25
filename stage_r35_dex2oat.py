"""Drop the unavailable cpuset action from the pinned Dex2oatPerformance profile."""

from hashlib import sha256
import json

PROFILE_PATH = 'system/etc/task_profiles.json'
PROFILE_SHA256 = '6abcfb2ef22c4a810bb249933067d599b44cd999d384a68e23b2d0f06144dc96'
PROFILE_PATCHED_SHA256 = '3cb9506c4de86d18e3231af919681668ea62a0b75d26c25a6a2d9d8c07af9f8d'


def _profile_block(*controllers: str) -> bytes:
    profile = {
        'Name': 'Dex2oatPerformance',
        'Actions': [
            {'Name': 'JoinCgroup', 'Params': {'Controller': controller, 'Path': 'dex2oat'}}
            for controller in controllers
        ],
    }
    # The r11 migration serialized the table with two spaces per indentation level.
    return b'\n'.join(b'    ' + line for line in json.dumps(profile, indent=2).encode().splitlines())


def patch_profiles(content: bytes) -> bytes:
    """Keep the cpu/dex2oat action and preserve the surrounding table bytes."""
    digest = sha256(content).hexdigest()
    if digest != PROFILE_SHA256:
        raise ValueError(f'{PROFILE_PATH} SHA-256 {digest} does not match {PROFILE_SHA256}')

    blocks = (_profile_block('cpu', 'cpuset'), _profile_block('cpuset', 'cpu'))
    matches = [block for block in blocks if block in content]
    if len(matches) != 1 or content.count(matches[0]) != 1:
        raise ValueError(f'Expected one Dex2oatPerformance block with cpu and cpuset joins in {PROFILE_PATH}')

    patched = content.replace(matches[0], _profile_block('cpu'), 1)
    digest = sha256(patched).hexdigest()
    if digest != PROFILE_PATCHED_SHA256:
        raise ValueError(f'r35 {PROFILE_PATH} SHA-256 {digest} does not match {PROFILE_PATCHED_SHA256}')
    return patched
