"""Repack system and product from the verified idle276 DSU, preserving all metadata."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile
import build_dsu
from build_marble_glass import digest
from marble_image import Image
import marble_repair276 as repair
import marble_se276 as se
import r46_erofs as erofs

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'linux-dsu/r63-idle276/Marble_MagicOS11_DSU-r63-idle276-trial.zip'
OUT = ROOT / 'linux-dsu/r63-repair276'
NAME = 'Marble_MagicOS11_DSU-r63-repair276-trial.zip'


def repack(part, image, scratch, tmp):
    tree = tmp / 'tree'
    nodes = erofs.extract(image, tree)
    expected = erofs.fingerprints(nodes, tree)
    if part == 'system':
        for path, pin in repair.PINS.items():
            dest = tree / path
            data = repair.worker(dest.read_bytes()) if path == repair.idle.SCRIPT else (repair.ROOT / repair.FILES[path]).read_bytes()
            if repair.sha256(data).hexdigest() != pin:
                raise ValueError(path)
            dest.write_bytes(data)
            nodes[path] = nodes[path][0], len(data)
            mode, uid, gid, _, attrs, stamp = expected[path]
            expected[path] = mode, uid, gid, pin, attrs, stamp
    else:
        for path in (repair.PAIR + '/MarbleBluetoothPair.apk', repair.PAIR):
            del nodes[path], expected[path]
    tar = scratch / (part + '.tar')
    erofs.write_tar(nodes, tree, tar)
    shutil.rmtree(tree)
    result = tmp / (part + '.img')
    subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '--workers=6',
                    '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet', result, tar], check=True)
    shutil.copyfile(result, image)
    result.unlink()
    subprocess.run(['fsck.erofs', image], check=True)
    if erofs.fingerprints(erofs.extract(image, tree), tree) != expected:
        raise ValueError(part + ' content or metadata mismatch')
    shutil.rmtree(tree)
    print(part, len(expected), 'paths including SELinux labels verified')
    return {'bytes': image.stat().st_size, 'sha256': digest(image)}


def main(verify):
    record = OUT / 'repair-readback.json'
    if verify:
        build_dsu.build_or_verify(OUT, True, {}, json.loads(record.read_text()), NAME)
        se.check_host(OUT / NAME)
        from inspect_marble_version import _identify
        if _identify(OUT / NAME, False)[0] != 'r63-marble-repair276':
            raise ValueError('Wrong release')
        return
    if record.exists() or (OUT / NAME).exists():
        raise FileExistsError(OUT)
    if digest(BASE) != '9adf0ec2eea9baa0b9a2112ef4d6c03b3f4971e7e31599422d9b66f1c87168d4':
        raise ValueError('Wrong idle276 source')
    OUT.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT) as scratch, TemporaryDirectory(dir=ROOT) as tmp:
        with ZipFile(BASE) as archive:
            archive.extractall(scratch)
        images = {p: Path(scratch) / (p + '.img') for p in build_dsu.IMAGES}
        parts = {}
        for part, image in images.items():
            parts[part + '_a'] = (repack(part, image, Path(scratch), Path(tmp)) if part in ('system','product')
                                  else {'bytes': image.stat().st_size, 'sha256': digest(image)})
        if sum((p['bytes'] + 1048575) // 1048576 for p in parts.values()) + 4 > 9216:
            raise ValueError('Partition budget exceeded')
        build_dsu.build_or_verify(OUT, False, images, parts, NAME)
        record.write_text(json.dumps(parts, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--verify', action='store_true')
    main(parser.parse_args().verify)
