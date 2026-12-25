"""Stage the r29 refresh helper and About overlay in the verified r28 product."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from prepare_dsu_r17_product import REFRESH_PATH
from prepare_dsu_r18 import ABOUT_PATH, ROOT, WORK, about_apk, replace_tar_entry

RELEASE = 'r29'
SOURCE_DIR = ROOT / 'refresh-rate-r29'
JAVA_FILES = ('RefreshApplication.java', 'RefreshPolicy.java')
REFRESH_APK = WORK / RELEASE / 'refresh/MarbleRefreshRate.apk'
BASELINE_SHA256 = 'c5c504ddd3a73198c03c8c2710f704413b848fa45028ca43a18038b4b64566e9'


def refresh_build_record(content):
    return {'apk_sha256': sha256(content).hexdigest(),
            'sources_sha256': {name: sha256((SOURCE_DIR / name).read_bytes()).hexdigest()
                               for name in ('AndroidManifest.xml', *JAVA_FILES)}}


def product_payloads():
    payload = REFRESH_APK.read_bytes()
    if json.loads(REFRESH_APK.with_suffix('.sources.json').read_bytes()) != refresh_build_record(payload):
        raise ValueError('Rebuild the r29 refresh helper from its current sources')
    with ZipFile(BytesIO(payload)) as apk:
        if not {'AndroidManifest.xml', 'classes.dex'}.issubset(apk.namelist()):
            raise ValueError('Incomplete r29 refresh APK')
    return {REFRESH_PATH: payload, ABOUT_PATH: about_apk(RELEASE)}


def verify_refresh_replacement(before, after):
    if sha256(before).hexdigest() != BASELINE_SHA256:
        raise ValueError('The r28 refresh APK differs from the verified r17 payload')
    with ZipFile(BytesIO(before)) as old, ZipFile(BytesIO(after)) as new:
        if new.read('classes.dex') == old.read('classes.dex'):
            raise ValueError('The r29 refresh APK still contains the previous DEX')


def main():
    payloads = product_payloads()

    def replace_refresh(original):
        verify_refresh_replacement(original, payloads[REFRESH_PATH])
        return payloads[REFRESH_PATH]

    destination = WORK / RELEASE / 'product.tar'
    with TemporaryDirectory(dir=destination.parent) as scratch:
        staged = Path(scratch) / 'refresh.tar'
        replace_tar_entry(WORK / 'r28/product.tar', staged, REFRESH_PATH, replace_refresh)
        replace_tar_entry(staged, destination, ABOUT_PATH, lambda _old: payloads[ABOUT_PATH])


if __name__ == '__main__':
    main()
