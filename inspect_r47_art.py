"""只读比较保留镜像的 DEX 和 VDEX，不预测实机编译是否成功。"""
import argparse
from pathlib import Path
from io import BytesIO
import json
from struct import unpack_from
from zipfile import ZipFile

from marble_image import Image
from prepare_dsu_r18 import WORK


def checksums(data):
    if len(data) < 60 or data[:8] != b'vdex027\0':
        raise ValueError('不支持的 VDEX 头')
    sections, kind, offset, size = unpack_from('<4I', data, 8)
    if (sections != 4 or kind != 0 or offset < 12 + sections * 12
            or not size or size % 4 or offset + size > len(data)):
        raise ValueError('无效的 VDEX 校验段')
    return unpack_from(f'<{size // 4}I', data, offset)


def inspect(image):
    source = Image(image)

    def read(path):
        return source.dump('system/' + path)

    config = read('etc/classpaths/bootclasspath.pb')
    rc = read('etc/init/hw/init.rc').splitlines()
    steps = [line.strip() for line in rc]
    order = [steps.index(step) for step in (b'exec_start derive_classpath', b'start odsign',
                                            b'wait_for_prop odsign.verification.done 1')]
    if order != sorted(order) or b'/apex/com.android.art/bin/odrefresh' not in read('bin/odsign'):
        raise ValueError('未确认启动时的 ART 检查链')
    stale = {}
    for name in ('telephony-common', 'hnTelephony-common', 'framework-magic', 'services'):
        path = f'framework/{name}.jar'
        if name == 'services':
            vdex = 'framework/oat/arm64/services.vdex'
        else:
            if ('/system/' + path).encode() not in config:
                raise ValueError(f'{name} 不在启动配置中')
            vdex = f'framework/boot-{name}.vdex'
            for arch in ('arm', 'arm64'):
                if read(f'framework/{arch}/boot-{name}.vdex') != ('/system/' + vdex).encode():
                    raise ValueError(f'{name} {arch} VDEX 目标不匹配')
        crcs = checksums(read(vdex))
        with ZipFile(BytesIO(read(path))) as jar:
            if jar.testzip() or len([p for p in jar.namelist() if p.endswith('.dex')]) != len(crcs):
                raise ValueError(f'{path} DEX 数量或 CRC 无效')
            for i, crc in enumerate(crcs, 1):
                key = 'classes.dex' if i == 1 else f'classes{i}.dex'
                actual = jar.getinfo(key).CRC
                if actual != crc:
                    stale[f'{name}/{key}'] = {'预编译': f'{crc:08x}', '当前': f'{actual:08x}'}
    return stale


def retained_images():
    local = Path(__file__).resolve().parent / 'linux-dsu'
    for directory, name in ((WORK, 'r46-compat-trial'), (WORK, 'r47-window-trial'),
                            (local, 'r58-background-trial'), (local, 'radio-touch-preflight'),
                            (local, 'radio-touch-ims-preflight')):
        image = directory / name / 'system.img'
        if image.is_file():
            yield name.rsplit('-', 1)[0], image

    trial = local / 'r61-marble'
    if (trial / 'system.img').is_file() or any(p.is_file() for p in trial.glob('*.zip')):
        yield trial.name, trial


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('image', nargs='?', type=Path, help='成品目录、ZIP 或 system.img')
    image = parser.parse_args().image
    images = [(image.name, image)] if image else list(retained_images())
    if not images:
        raise SystemExit('未找到可检查的 system.img')
    for release, image in images:
        print(release, json.dumps(inspect(image), ensure_ascii=False, indent=2))
