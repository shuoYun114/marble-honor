"""Build the additive system_ext variant from the retained r63 data/NFC DSU."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import build_dsu
from build_marble_glass import digest
from marble_image import Image
import r46_erofs as erofs

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'linux-dsu/r63-marble/r63.zip'
OUT = ROOT / 'linux-dsu/r63-share-gallery'
NAME = 'Marble_MagicOS11_DSU-r63-share-gallery-trial.zip'
A70 = Path('/mnt/d/system/a70_unpack/parts/system_a.img')
EDITOR = Path('/mnt/d/system/coloros404-product_a/data-app/MiMediaEditor/MiMediaEditor.apk')
XML = ROOT / 'marble-share-r63/privapp-permissions-marble-gallery.xml'
PINS = {
    'priv-app/MiuiGallery/MIUIGallery.apk': '35c2e077d21d4f343df9fc14f3ca073e1256c1d775e7efeac6cee7ba9f601552',
    'app/MiMediaEditor/MiMediaEditor.apk': '7d12f3c9f4a92171df92b4a332e5383e2f7cbef182765ffed6728f4808e0c93b',
}


def stage(image, work, candidate):
    tree = work / 'tree'
    nodes = erofs.extract(image, tree)
    before = erofs.fingerprints(nodes, tree)
    files = {'etc/permissions/' + XML.name: XML.read_bytes()}
    for path, pin in PINS.items():
        data = Image(A70).dump('system/' + path) if path.startswith('priv-app/') else EDITOR.read_bytes()
        if sha256(data).hexdigest() != pin:
            raise ValueError(path)
        files[path] = data
    for path, data in list(files.items()):
        if path.endswith('.apk'):
            from io import BytesIO
            with ZipFile(BytesIO(data)) as apk:
                for entry in apk.namelist():
                    if entry.startswith('lib/arm64-v8a/') and entry.endswith('.so'):
                        files[str(Path(path).parent / 'lib/arm64' / Path(entry).name)] = apk.read(entry)
    for path, data in files.items():
        for parent in reversed(Path(path).parents):
            if str(parent) not in nodes:
                (tree / parent).mkdir()
                nodes[str(parent)] = nodes['priv-app/RtMiCloudSDK'][0], 0
        with (tree / path).open('xb') as stream:
            stream.write(data)
        nodes[path] = nodes['etc/permissions/miui-libraries.xml'][0], len(data)
    expected = erofs.fingerprints(nodes, tree)
    if any(expected[p] != v for p, v in before.items()) or len(files) != 61:
        raise ValueError('Unexpected original path change or JNI count')
    tar = work / 'ext.tar'
    erofs.write_tar(nodes, tree, tar)
    subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '--workers=6',
                    '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet', candidate, tar], check=True)
    tar.unlink()
    subprocess.run(['fsck.erofs', candidate], check=True)
    readback = work / 'readback'
    if erofs.fingerprints(erofs.extract(candidate, readback), readback) != expected:
        raise ValueError('system_ext readback mismatch')
    print(f'system_ext {len(before)} → {len(expected)} paths, {candidate.stat().st_size} bytes')
    return {k: v[3] for k, v in expected.items() if k not in before}


def main(verify):
    OUT.mkdir(parents=True, exist_ok=True)
    record = OUT / 'gallery-readback.json'
    with TemporaryDirectory(dir=OUT) as tmp:
        work = Path(tmp)
        images = {p: work / (p + '.img') for p in build_dsu.IMAGES}
        if verify:
            report = json.loads(record.read_text())
            for path, pin in PINS.items():
                if sha256(Image(OUT / NAME, 'system_ext').dump(path)).hexdigest() != pin:
                    raise ValueError(path)
        else:
            if record.exists() or (OUT / NAME).exists():
                raise FileExistsError(OUT)
            if digest(BASE) != 'faca9086fcf0a1934dcd5876a48438d95399e5ddf6ec03a846379ee18d09f77b':
                raise ValueError('Unexpected baseline')
            with ZipFile(BASE) as archive:
                archive.extractall(work)
            candidate = work / 'new.img'
            added = stage(images['system_ext'], work, candidate)
            candidate.replace(images['system_ext'])
            parts = {p + '_a': {'bytes': f.stat().st_size, 'sha256': digest(f)} for p, f in images.items()}
            total = sum((v['bytes'] + 1048575) // 1048576 * 1048576 for v in parts.values())
            print('Aligned partition bytes:', total)
            if total + 4194304 > 9 * 1024**3:
                raise ValueError('9 GiB partition budget exceeded')
            report = {'partitions': parts, 'added': added}
        build_dsu.build_or_verify(OUT, verify, images, report['partitions'], NAME)
        if not verify:
            record.write_text(json.dumps(report, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--verify', action='store_true')
    main(parser.parse_args().verify)
