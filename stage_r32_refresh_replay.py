"""Stage the signed r32 refresh helper and About overlay in the r31 product."""

from hashlib import sha256
from io import BytesIO
import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from prepare_dsu_r17_product import REFRESH_PATH
from prepare_dsu_r18 import ABOUT_PATH, ROOT, WORK, about_apk, replace_tar_entry

RELEASE = 'r32'
SOURCE_DIR = ROOT / 'refresh-rate-r32'
JAVA_FILES = ('RefreshApplication.java', 'RefreshPolicy.java')
REFRESH_APK = WORK / RELEASE / 'refresh/MarbleRefreshRate.apk'
BASELINE_SHA256 = 'adb3011bae70c87749c7e502d138737b9cdf2dc02152b1c4595613db6946874b'


def refresh_build_record(content):
    files = ('AndroidManifest.xml', *JAVA_FILES)
    return {'apk_sha256': sha256(content).hexdigest(),
            'sources_sha256': {name: sha256((SOURCE_DIR / name).read_bytes()).hexdigest() for name in files}}


def verify_refresh_replacement(before, after):
    if sha256(before).hexdigest() != BASELINE_SHA256:
        raise ValueError('The r31 refresh APK differs from the verified r29 payload')
    with ZipFile(BytesIO(before)) as old, ZipFile(BytesIO(after)) as new:
        if not {'AndroidManifest.xml', 'classes.dex'}.issubset(new.namelist()):
            raise ValueError('Incomplete r32 refresh APK')
        if new.read('classes.dex') == old.read('classes.dex'):
            raise ValueError('The r32 refresh APK still contains the previous DEX')


def verify_signed_payloads(payloads):
    from build_refresh_apk import verify_project_certificate

    sdk = os.environ.get('ANDROID_SDK_ROOT') or os.environ.get('ANDROID_HOME')
    if not sdk:
        raise ValueError('Set ANDROID_SDK_ROOT to verify r32 APK signatures')
    signer = Path(sdk) / 'build-tools/36.0.0/lib/apksigner.jar'
    if not signer.is_file():
        raise FileNotFoundError(signer)
    with TemporaryDirectory() as scratch:
        for path, payload in payloads.items():
            apk = Path(scratch) / Path(path).name
            apk.write_bytes(payload)
            verify_project_certificate(signer, apk)


def product_payloads():
    payload = REFRESH_APK.read_bytes()
    if json.loads(REFRESH_APK.with_suffix('.sources.json').read_bytes()) != refresh_build_record(payload):
        raise ValueError('Rebuild the r32 refresh helper from its current sources')
    payloads = {REFRESH_PATH: payload, ABOUT_PATH: about_apk(RELEASE)}
    verify_signed_payloads(payloads)
    return payloads


def main():
    payloads = product_payloads()

    def replace_refresh(original):
        verify_refresh_replacement(original, payloads[REFRESH_PATH])
        return payloads[REFRESH_PATH]

    destination = WORK / RELEASE / 'product.tar'
    with TemporaryDirectory(dir=destination.parent) as scratch:
        intermediate = Path(scratch) / 'refresh.tar'
        replace_tar_entry(WORK / 'r29/product.tar', intermediate, REFRESH_PATH, replace_refresh)
        replace_tar_entry(intermediate, destination, ABOUT_PATH, lambda _old: payloads[ABOUT_PATH])


if __name__ == '__main__':
    main()
