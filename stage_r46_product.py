"""r46 产品归档：保留 r45 的全部资源，只追加两个经项目签名的 RRO。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import shutil
import tarfile
from tempfile import TemporaryDirectory

from build_dsu import r46_baseline
from build_r46_overlays import UNSIGNED, verify_signed
from inspect_dsu_inputs import verify_image
from prepare_dsu_r7_product import add
from prepare_dsu_r18 import WORK
from r46_erofs import repack


OVERLAYS = WORK / 'r46-overlays'
PATHS = {name: 'overlay/' + name.replace('-unsigned.apk', '.apk') for name in UNSIGNED}


def signed_payloads(directory: Path):
    payloads = {}
    for name, target in PATHS.items():
        apk = directory / 'signed' / Path(target).name
        if not apk.is_file() or apk.is_symlink():
            raise FileNotFoundError(f'缺少已签名的 r46 覆盖包：{apk}')
        digest = verify_signed(directory / name, apk)
        data = apk.read_bytes()
        if sha256(data).hexdigest() != digest:
            raise ValueError(f'签名验证后文件发生变化：{target}')
        payloads[target] = data
    return payloads


def stage_product(destination: Path, directory: Path = OVERLAYS):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    payloads = signed_payloads(directory)
    return append_overlays(destination, payloads, r46_baseline())


def append_overlays(destination, payloads, baseline):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    images, verified, _ = baseline
    pin = verified['product_a']
    with TemporaryDirectory(dir=destination.parent) as tmp:
        root = Path(tmp)
        source, archive = root / 'product.img', root / 'product.tar'
        shutil.copyfile(images['product'], source)
        verify_image(source, 'r45 product', pin['bytes'], pin['sha256'])
        nodes = repack(source, root / 'tree', archive)
        if len(nodes) != 191 or 'overlay' not in nodes or nodes.keys() & payloads.keys():
            raise ValueError('r45 产品归档路径不符，或已含候选覆盖包')
        with tarfile.open(archive, 'a', format=tarfile.PAX_FORMAT) as tar:
            for path, payload in payloads.items():
                if Path(path).parent.as_posix() != 'overlay' or not path.endswith('.apk'):
                    raise ValueError(f'异常覆盖包路径 {path}')
                add(tar, path, BytesIO(payload), len(payload))
        archive.rename(destination)
    return {path: sha256(data).hexdigest() for path, data in payloads.items()}


if __name__ == '__main__':
    for name, digest in stage_product(OVERLAYS / 'product.tar').items():
        print(f'{name}: {digest}')
