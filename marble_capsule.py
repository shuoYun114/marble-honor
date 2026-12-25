"""只读校验 r59-connect 五分区，离线构建竖屏 SystemUI RRO。"""

import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from build_about_overlay import tool
from build_dsu import IMAGES
import build_marble_glass as r59
from build_r46_overlays import verify_signed
from stage_r42_product import SYSUI_R42_PATH, SYSUI_R42_SHA256
from stage_r45_system import _check_source


SOURCE = Path(__file__).resolve().with_name('capsule-position')
OUTPUT = 'MarblePortCapsulePosition-unsigned.apk'
TARGET = 'overlay/MarblePortCapsulePosition.apk'
UNSIGNED = {OUTPUT: '72f7bf6d5b93a7f6cbfb8f5313ca45651fb4e2989c1c7abfa85c315cc2d52f5c'}
# 保留 r42 的 PIN 样式、原有开孔和状态栏高度。
FRAMEWORK = 'system/framework/framework-res.apk'
SYSTEMUI = 'system/priv-app/SystemUI/SystemUI.apk'
OEM = 'product_h/overlay/SystemUIResOverlay.apk'
SYSTEM_PINS = {
    FRAMEWORK: '5e9fe887d7305361a417869c45c8c9d966db0d1e7df46f6aa584baa168677465',
    SYSTEMUI: '4fb28153c2c3e87cd64932b87a5f29645684d37b45d8023e20645a1bcd96755b',
    OEM: 'ae7abfd35454d167d86b91a294093ccc7a9897689194f65b52a8858392c86277',
}
PRODUCT_PINS = {
    SYSUI_R42_PATH: SYSUI_R42_SHA256,
    'overlay/MarblePanelOverlay.apk': '110653b5892ea1b883764fea6e4681aa4045ca4f2fb0dd691388954915294eae',
}


def _r59_images():
    # 与玻璃效果分支共用已锁定的 r59-connect 发行校验表，不读取该分支的产物。
    records = r59.base_records()
    images = {part: r59.BASE / (part + '.img') for part in IMAGES}
    for part, image in images.items():
        expected = records[part + '_a']
        if image.stat().st_size != expected['bytes'] or r59.digest(image) != expected['sha256']:
            raise ValueError(f'{image.name} 与 r59-connect 发行校验表不符')
    return images


def _extract(image: Path, entry: str, expected: str, scratch: Path) -> Path:
    data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + entry, image])
    _check_source(data, expected, entry)
    apk = scratch / Path(entry).name
    apk.write_bytes(data)
    return apk


def compile_candidate(scratch: Path) -> Path:
    """在独立临时目录中提取通过校验的基线资源并链接未签名候选包。"""
    images = _r59_images()
    for part, pins in [('system', SYSTEM_PINS), ('product', PRODUCT_PINS)]:
        for entry, digest in pins.items():
            _extract(images[part], entry, digest, scratch)
    compiled = scratch / 'compiled.zip'
    apk = scratch / OUTPUT
    tool('aapt2', 'compile', '--dir', SOURCE / 'res', '-o', compiled)
    tool('aapt2', 'link', '-I', scratch / 'framework-res.apk', '--manifest',
         SOURCE / 'AndroidManifest.xml', '--no-resource-deduping', '--no-resource-removal',
         '-o', apk, compiled)
    _check_source(apk.read_bytes(), UNSIGNED[OUTPUT], OUTPUT)
    return apk


def build(output: Path) -> Path:
    if output.exists() or output.is_symlink():
        raise FileExistsError(output)
    with TemporaryDirectory(dir=output.parent) as tmp:
        data = compile_candidate(Path(tmp)).read_bytes()
        with output.open('xb') as stream:
            stream.write(data)
    return output


def signed_payloads(directory: Path) -> dict[str, bytes]:
    """沿用项目签名校验，返回供 product 追加的单个资源包，不写镜像。"""
    unsigned = directory / OUTPUT
    signed = directory / 'signed' / Path(TARGET).name
    for path in (unsigned, signed):
        if not path.is_file() or path.is_symlink():
            raise FileNotFoundError(path)
    # 在同一份私有副本上完成校验和交付，避免原目录中的文件被替换。
    with TemporaryDirectory() as tmp:
        src, apk = Path(tmp) / OUTPUT, Path(tmp) / signed.name
        src.write_bytes(unsigned.read_bytes())
        data = signed.read_bytes()
        apk.write_bytes(data)
        digest = verify_signed(src, apk, pins=UNSIGNED)
        _check_source(data, digest, signed.name)
        return {TARGET: data}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', type=Path, default=SOURCE / OUTPUT)
    print(build(parser.parse_args().output))
