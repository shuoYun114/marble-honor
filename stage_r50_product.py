"""r50 界面候选。只追加三个通过项目签名验证的资源包，保留原 product 的全部记录。"""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory

import build_r46_overlays as overlays
import build_r50_about as about
import build_r50_guide_us as guide
from build_dsu import r50_inputs, verify_published_baseline
from prepare_dsu_r18 import WORK
from stage_r45_system import _check_source
from stage_r46_product import append_overlays

REPORT = '18d23753aa6ca6b59e6acf44dff611881e5fb243fe5f48994399a5464f54fc1f'
SYSTEM_REPORT = '40bd71508cbaaf24f032528dae3aa674ff5209c965d6e3c343a1ca174f252d33'
UI = 'MarblePortSystemUIR46-unsigned.apk'
SOURCES = {UI: 'r46-overlays', about.OUTPUT: 'r50-about', guide.OUTPUT: 'r50-guide-us'}
PINS = {UI: overlays.UNSIGNED[UI], **about.UNSIGNED, **guide.UNSIGNED}
DIRECTORY = WORK / 'r50-product-candidate'


def baseline():
    report = WORK / 'r50-tree-trial/system-verification.json'
    _check_source(report.read_bytes(), SYSTEM_REPORT, str(report))
    return verify_published_baseline(r50_inputs(), 'r50-tree', REPORT)


def prepare(directory):
    if directory.exists() or directory.is_symlink():
        raise FileExistsError(directory)
    baseline()
    guide.check_inputs()
    with TemporaryDirectory(dir=directory.parent) as tmp:
        pending = Path(tmp) / 'candidate'
        pending.mkdir()
        for name, folder in SOURCES.items():
            data = (WORK / folder / name).read_bytes()
            _check_source(data, PINS[name], name)
            (pending / name).write_bytes(data)
        pending.rename(directory)


def signed_payloads(directory):
    result = {}
    # 复制后检查同一份快照，避免签名核对期间原路径内容发生变化。
    with TemporaryDirectory() as tmp:
        for name in SOURCES:
            signed = name.replace('-unsigned.apk', '.apk')
            unsigned_src = directory / name
            signed_src = directory / 'signed' / signed
            for path in (unsigned_src, signed_src):
                if not path.is_file() or path.is_symlink():
                    raise FileNotFoundError(path)
            original, apk = Path(tmp) / name, Path(tmp) / signed
            original.write_bytes(unsigned_src.read_bytes())
            data = signed_src.read_bytes()
            apk.write_bytes(data)
            digest = overlays.verify_signed(original, apk, pins=PINS)
            _check_source(data, digest, signed)
            result['overlay/' + signed] = data
    return result


def stage_product(destination, directory=DIRECTORY):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    guide.check_inputs()
    return append_overlays(destination, signed_payloads(directory), baseline())


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=('prepare', 'sign', 'stage'))
    action = parser.parse_args().action
    if action == 'prepare':
        prepare(DIRECTORY)
    elif action == 'sign':
        guide.check_inputs()
        overlays.sign(DIRECTORY, WORK / 'r41/about/about-r41-key.jks', pins=PINS)
    else:
        for path, digest in stage_product(DIRECTORY / 'product.tar').items():
            print(path, digest)
