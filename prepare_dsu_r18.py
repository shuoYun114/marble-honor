"""Prepare the r18 system and product archives from the verified offline candidates."""
from hashlib import file_digest, sha256
from io import BytesIO
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory

from build_about_overlay import SETTINGS_SHA256
from prepare_dsu_r17_product import ABOUT_PATH
from stage_r18_agp import patch_agp_config

ROOT = Path(__file__).resolve().parent
WORK = ROOT / 'work/dsu'
R18 = WORK / 'r18'
AGP_PATH = 'product_h/region_comm/china/xml/agp_config.xml'
CAMERA_TAR_SHA256 = 'c0b4a2d344acbf8a25d1bb58f52058ab04375f06a6c99ea30dcc06883cfd1c06'
BUFFER = 4 << 20


def about_apk(release='r18'):
    path = WORK / release / 'about/MarblePortAbout.apk'
    apk = path.read_bytes()
    expected = {'release': release, 'settings_sha256': SETTINGS_SHA256, 'apk_sha256': sha256(apk).hexdigest()}
    if json.loads(path.with_suffix('.build.json').read_bytes()) != expected:
        raise ValueError(f'Expected the compiled {release} About overlay')
    return apk


def replace_tar_entry(source, destination, name, transform):
    replace_tar_entries(source, destination, {name: transform})


def replace_tar_entries(source, destination, transforms):
    seen = set()
    with TemporaryDirectory(dir=destination.parent) as tmp:
        pending = Path(tmp) / destination.name
        with tarfile.open(source, 'r|', bufsize=BUFFER) as old, tarfile.open(
            pending, 'w|', format=tarfile.PAX_FORMAT, bufsize=BUFFER, copybufsize=BUFFER,
        ) as new:
            for item in old:
                stream = old.extractfile(item) if item.isfile() else None
                name = item.name.removeprefix('./')
                if name in transforms:
                    if name in seen or stream is None:
                        raise ValueError(f'Expected one regular entry at {name}')
                    seen.add(name)
                    payload = transforms[name](stream.read())
                    item.size = len(payload)
                    item.pax_headers.pop('size', None)
                    stream = BytesIO(payload)
                new.addfile(item, stream)
        if missing := transforms.keys() - seen:
            raise ValueError(f'Missing TAR entry at {min(missing)}')
        pending.replace(destination)


def main():
    about = about_apk()
    camera_tar = R18 / 'camera-product.tar'
    with camera_tar.open('rb') as source:
        if file_digest(source, 'sha256').hexdigest() != CAMERA_TAR_SHA256:
            raise ValueError('Camera product TAR differs from the staged candidate')
    replace_tar_entry(camera_tar, R18 / 'product.tar', ABOUT_PATH, lambda _old: about)
    replace_tar_entry(WORK / 'r17/system.tar', R18 / 'system.tar', AGP_PATH, patch_agp_config)


if __name__ == '__main__':
    main()
