"""Stage the r26 pairing helper and About overlay in the verified r25 product."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from zipfile import ZipFile

from prepare_dsu_r18 import ABOUT_PATH, ROOT, WORK, about_apk, replace_tar_entry
from prepare_dsu_r17_product import PAIR_PATH


RELEASE = 'r26'
SOURCE_DIR = ROOT / 'bluetooth-pair-r26'
JAVA_FILES = ('PairActivity.java',)
PAIR_APK = WORK / RELEASE / 'pairing/MarbleBluetoothPair.apk'
BASELINE_PAIR_SHA256 = '48e108fd2f4ed223749de135692e411c928d6953a9a40114dad2bcab2ede6095'
PAIR_CERT_SHA256 = '0045b687ccc9df5bd3b0953fc96afce7715562b7f75d46950d846c3c49f34000'


def pairing_build_record(content):
    return {'apk_sha256': sha256(content).hexdigest(),
            'sources_sha256': {name: sha256((SOURCE_DIR / name).read_bytes()).hexdigest()
                               for name in ('AndroidManifest.xml', *JAVA_FILES)}}


def pairing_apk():
    payload = PAIR_APK.read_bytes()
    if json.loads(PAIR_APK.with_suffix('.sources.json').read_bytes()) != pairing_build_record(payload):
        raise ValueError('Rebuild the r26 pairing helper from its current sources')
    with ZipFile(BytesIO(payload)) as apk:
        if not {'AndroidManifest.xml', 'classes.dex'}.issubset(apk.namelist()):
            raise ValueError('Incomplete r26 pairing APK')
    return payload


def product_payloads():
    return {PAIR_PATH: pairing_apk(), ABOUT_PATH: about_apk(RELEASE)}


def verify_pairing_replacement(before, after):
    if sha256(before).hexdigest() != BASELINE_PAIR_SHA256:
        raise ValueError('The original pairing APK differs from the verified r17 payload')
    with ZipFile(BytesIO(before)) as old, ZipFile(BytesIO(after)) as new:
        if new.read('classes.dex') == old.read('classes.dex'):
            raise ValueError('The r26 pairing APK still contains the previous DEX')


def main():
    payloads = product_payloads()

    def replace_pairing(original):
        verify_pairing_replacement(original, payloads[PAIR_PATH])
        return payloads[PAIR_PATH]

    destination = WORK / RELEASE / 'product.tar'
    with TemporaryDirectory(dir=destination.parent) as scratch:
        staged = Path(scratch) / 'pairing.tar'
        replace_tar_entry(WORK / 'r25/product.tar', staged, PAIR_PATH, replace_pairing)
        replace_tar_entry(staged, destination, ABOUT_PATH, lambda _old: payloads[ABOUT_PATH])


if __name__ == '__main__':
    main()
