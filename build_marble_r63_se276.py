"""Fresh DSU only. Install one stock Xiaomi SE service, retaining all access checks."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import build_dsu
import build_marble_r63_perf276 as perf
from build_marble_glass import digest
from marble_image import Image
from marble_panel_r63 import check_no_panel
import marble_se276 as se
import marble_idle276 as idle
import r46_erofs as erofs

BASE = perf.OUT / perf.NAME
OUT = perf.ROOT / 'linux-dsu/r63-mi-se276'
NAME = 'Marble_MagicOS11_DSU-r63-mi-se276-trial.zip'


def main(verify, low_power=False):
    out = perf.ROOT / 'linux-dsu/r63-idle276' if low_power else OUT
    name = NAME.replace('mi-se276', 'idle276') if low_power else NAME
    record = out / 'se-readback.json'
    parts = json.loads(perf.BASE.with_name('modules-readback.json').read_text())['partitions']
    parts['vendor_a'] = json.loads((perf.OUT / 'perf-readback.json').read_text())['vendor_a']
    if verify:
        parts['system_a'] = json.loads(record.read_text())['system_a']
        build_dsu.build_or_verify(out, True, {}, parts, name)
        system = Image(out / name)
        check_no_panel(system)
        if idle.sha256(system.dump(idle.SCRIPT)).hexdigest() != (idle.TARGET if low_power else idle.SOURCE):
            raise ValueError('Unexpected refresh script')
        se.check_host(out / name)
        if se.identify(system) != 'r63-marble-mi-se276':
            raise ValueError('Wrong SE service')
        return
    if record.exists() or (out / name).exists():
        raise FileExistsError(out)
    if digest(BASE) != '60af9aaf624ec3528d6170b2c05465138b6d73c90f169219f894f360bad8e2de':
        raise ValueError('Wrong perf276 baseline')
    se.check_host(BASE)
    out.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=out) as scratch, TemporaryDirectory(dir=perf.ROOT) as tmp:
        with ZipFile(BASE) as archive:
            archive.extractall(scratch)
        images = {p: Path(scratch) / (p + '.img') for p in build_dsu.IMAGES}
        tree = Path(tmp) / 'tree'
        nodes = erofs.extract(images['system'], tree)
        expected = erofs.fingerprints(nodes, tree)
        if {p for p in nodes if p.startswith(se.DIR + '/')} != se.STALE | {se.SERVICE}:
            raise ValueError('Unexpected SE directory')
        mode, uid, gid, pin, attrs, stamp = expected[se.SERVICE]
        if pin != se.HONOR:
            raise ValueError('Unexpected SE source')
        for p in se.STALE:
            del expected[p], nodes[p]
        shutil.copyfile(se.APK, tree / se.SERVICE)
        nodes[se.SERVICE] = nodes[se.SERVICE][0], se.APK.stat().st_size
        expected[se.SERVICE] = mode, uid, gid, se.XIAOMI_SE, attrs, stamp
        if low_power:
            f = tree / idle.SCRIPT
            data = idle.patch(f.read_bytes())
            f.write_bytes(data)
            nodes[idle.SCRIPT] = nodes[idle.SCRIPT][0], len(data)
            mode, uid, gid, _, attrs, stamp = expected[idle.SCRIPT]
            expected[idle.SCRIPT] = mode, uid, gid, idle.TARGET, attrs, stamp
        tar = Path(scratch) / 'system.tar'
        erofs.write_tar(nodes, tree, tar)
        shutil.rmtree(tree)
        image = Path(tmp) / 'system.img'
        subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '--workers=6',
                        '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet', image, tar], check=True)
        shutil.copyfile(image, images['system'])
        image.unlink()
        image = images['system']
        subprocess.run(['fsck.erofs', image], check=True)
        if erofs.fingerprints(erofs.extract(image, tree), tree) != expected:
            raise ValueError('System metadata or content differs')
        shutil.rmtree(tree)
        print('Verified system paths', len(expected), 'including all SELinux labels')
        parts['system_a'] = {'bytes': image.stat().st_size, 'sha256': digest(image)}
        if sum((p['bytes'] + 1048575) // 1048576 for p in parts.values()) + 4 > 9216:
            raise ValueError('Partition budget exceeded')
        build_dsu.build_or_verify(out, False, images, parts, name)
        record.write_text(json.dumps({'system_a': parts['system_a'], 'service': se.XIAOMI_SE,
                                     'removed': sorted(se.STALE)}, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--verify', action='store_true')
    parser.add_argument('--idle', action='store_true')
    args = parser.parse_args()
    main(args.verify, args.idle)
