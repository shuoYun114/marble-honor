"""独立的关于页候选，保留内存文字与操作，只调整扩展内存标签的背景。"""

import argparse
from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from build_about_overlay import PORT_INFO_PATH, PORT_MAP_PATH, tool
from build_r46_overlays import ABOUT, FRAMEWORK, PINS, SETTINGS, _compile, sign
from prepare_dsu_r18 import WORK
from stage_r45_system import _check_source, _replace_once
from stage_r50_system import read

OUTPUT = 'MarblePortAboutR50-unsigned.apk'
UNSIGNED = {OUTPUT: 'c2962cb4602a9708e13eb8a747ce7d48bca28a56eeb3da90052329fd22a92cdc'}
IMAGE = WORK / 'r50-tree-preflight/system.img'
COLOR = 'color/smart_ram_card_color'


def build(destination: Path):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        root = Path(tmp)
        for path in (FRAMEWORK, SETTINGS):
            data = read(IMAGE, path)
            _check_source(data, PINS[path], path)
            (root / Path(path).name).write_bytes(data)
        settings = root / 'Settings.apk'
        for suffix in ('', '_land'):
            layout = f'res/layout/device_cpu_storage_preference{suffix}.xml'
            xml = tool('aapt2', 'dump', 'xmltree', settings, '--file', layout)
            if xml.count('cardBackgroundColor(0x7f04010d)=@0x7f060d6f') != 1:
                raise ValueError(f'内存卡片背景不匹配 {layout}')
        (root / 'res/xml').mkdir(parents=True)
        for path, pin in ABOUT.items():
            data = (WORK / 'r45/about' / path).read_bytes()
            _check_source(data, pin, path)
            if path == 'AndroidManifest.xml':
                data = _replace_once(data, b'.about.r45"', b'.about.r50"', path)
                data = _replace_once(data, b'priority="550"', b'priority="600"', path)
            elif path == PORT_INFO_PATH:
                data = _replace_once(data, b'android:summary="r45"', b'android:summary="r50"', path)
            elif path == PORT_MAP_PATH:
                mapping = ET.fromstring(data)
                ET.SubElement(mapping, 'item', target=COLOR, value='#00000000')
                ET.indent(mapping, space='    ')
                data = ET.tostring(mapping) + b'\n'
            (root / path).write_bytes(data)
        pending = root / 'unsigned'
        pending.mkdir()
        _compile(root, root / 'framework-res.apk', pending / OUTPUT, '-I', settings, '--package-id', '0x80')
        _check_source((pending / OUTPUT).read_bytes(), UNSIGNED[OUTPUT], OUTPUT)
        pending.rename(destination)
    return destination / OUTPUT


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sign', action='store_true', help='用原项目证书签名关于页候选')
    directory = WORK / 'r50-about'
    if parser.parse_args().sign:
        sign(directory, WORK / 'r41/about/about-r41-key.jks', pins=UNSIGNED)
    else:
        print(build(directory))
