"""Repack only system, preserving the validated gallery DSU."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import build_dsu
import build_marble_r63_gallery as gallery
from build_marble_glass import digest
from marble_image import Image
import r46_erofs as erofs

BASE = gallery.OUT / gallery.NAME
OUT = gallery.ROOT / 'linux-dsu/r63-panel'
NAME = 'Marble_MagicOS11_DSU-r63-panel-trial.zip'
SRC = gallery.ROOT / 'marble-panel-r63'
from marble_panel_r63 import PINS, MODULE_PINS, CLEAN_MODULE_PINS, PANEL_ONLY, check_no_panel


def main(verify, modules=False, clean=False):
    out = gallery.ROOT / ('linux-dsu/r63-systemhook' if clean else 'linux-dsu/r63-modules') if modules else OUT
    name = NAME.replace('r63-panel', 'r63-systemhook' if clean else 'r63-modules') if modules else NAME
    pins = CLEAN_MODULE_PINS if clean else MODULE_PINS if modules else PINS
    out.mkdir(exist_ok=True)
    record = out / ('modules-readback.json' if modules else 'panel-readback.json')
    if verify:
        report = json.loads(record.read_text())
        build_dsu.build_or_verify(out, True, {}, report['partitions'], name)
        from hashlib import sha256
        system = Image(out / name)
        if clean:
            check_no_panel(system)
        if {k: sha256(system.dump(k)).hexdigest() for k in pins} != pins:
            raise ValueError('Panel artifact mismatch')
        return
    if record.exists() or (out / name).exists():
        raise FileExistsError(out)
    if digest(BASE) != 'a1e59e9046cfa1e7aaebd3d87c522ef2f42f2ed3c401a62b1b306fc91581c025':
        raise ValueError('Wrong gallery baseline')
    with TemporaryDirectory(dir=out) as tmp, TemporaryDirectory(dir='/mnt/e' if modules else tmp) as scratch:
        work = Path(scratch if clean else tmp)
        with ZipFile(BASE) as archive:
            archive.extractall(work)
        images = {p: work / (p + '.img') for p in build_dsu.IMAGES}
        system = images['system']
        tree = Path(tmp) / 'tree'
        nodes = erofs.extract(system, tree)
        system.unlink()
        if clean:
            system = images['system'] = Path(tmp) / 'system.img'
        before = erofs.fingerprints(nodes, tree)
        templates = {} if clean else {
            'system/framework/marblehook/lockpanel.apk': 'system/framework/marblehook/marblehook-builtin.apk',
            'system/etc/marblehook/modules.d/lockpanel.json': 'system/etc/marblehook/modules.d/00-marble-builtin.json',
        }
        if clean and set(PANEL_ONLY).intersection(nodes):
            raise ValueError('Expected clean gallery baseline')
        if modules:
            templates['system/framework/marblehook/gallery-compat.apk'] = 'system/framework/marblehook/marblehook-builtin.apk'
            templates['system/etc/marblehook/modules.d/gallery-compat.json'] = 'system/etc/marblehook/modules.d/00-marble-builtin.json'
        if set(pins) - nodes.keys() != templates.keys():
            raise ValueError('Unexpected baseline paths')
        for path in pins:
            f = tree / path
            src = gallery.ROOT / 'marble-modules-r63' if modules and pins[path] != PINS.get(path) else SRC
            if clean and f.name == 'MarbleHookSettings.apk':
                src = gallery.ROOT / 'marble-systemhook-r63'
            shutil.copyfile(src / f.name, f)
            nodes[path] = nodes[templates.get(path, path)][0], f.stat().st_size
        expected = erofs.fingerprints(nodes, tree)
        if {k: v[3] for k, v in expected.items() if before.get(k) != v} != pins:
            raise ValueError('Unexpected changes')
        print('Validated', len(pins), 'files. Writing system image.')
        tar = Path(scratch) / 'system.tar'
        erofs.write_tar(nodes, tree, tar)
        shutil.rmtree(tree)
        subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '--workers=6',
                        '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet', system, tar], check=True)
        tar.unlink()
        subprocess.run(['fsck.erofs', system], check=True)
        if erofs.fingerprints(erofs.extract(system, tree), tree) != expected:
            raise ValueError('Readback differs')
        shutil.rmtree(tree)
        print('Full metadata and content readback passed', len(expected))
        parts = {p + '_a': {'bytes': f.stat().st_size, 'sha256': digest(f)} for p, f in images.items()}
        if sum((v['bytes'] + 1048575) // 1048576 for v in parts.values()) + 4 > 9216:
            raise ValueError('Partition budget exceeded')
        build_dsu.build_or_verify(out, False, images, parts, name)
        record.write_text(json.dumps({'partitions': parts, 'changes': pins}, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--modules', action='store_true')
    parser.add_argument('--clean-modules', action='store_true')
    args = parser.parse_args()
    main(args.verify, args.modules or args.clean_modules, args.clean_modules)
