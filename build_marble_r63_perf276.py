"""Repack only vendor. The DSU continues to use the Lunaris boot and DLKM."""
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
from marble_panel_r63 import check_no_panel
import marble_perf276 as perf
import r46_erofs as erofs

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'linux-dsu/r63-systemhook/Marble_MagicOS11_DSU-r63-systemhook-trial.zip'
OUT = ROOT / 'linux-dsu/r63-perf276'
NAME = 'Marble_MagicOS11_DSU-r63-perf276-trial.zip'


def main(verify):
    record = OUT / 'perf-readback.json'
    parts = json.loads(BASE.with_name('modules-readback.json').read_text())['partitions']
    if verify:
        parts['vendor_a'] = json.loads(record.read_text())['vendor_a']
        build_dsu.build_or_verify(OUT, True, {}, parts, NAME)
        check_no_panel(Image(OUT / NAME))
        vendor = Image(OUT / NAME, 'vendor')
        if {p: perf.sha256(vendor.dump(p)).hexdigest() for p in perf.FILES} != perf.TARGET:
            raise ValueError('vendor readback failed')
        return
    if record.exists() or (OUT / NAME).exists():
        raise FileExistsError(OUT)
    if digest(BASE) != '081609d291200d407f71c24eb79056423b74fc16cb966a5c2244912e08260bee':
        raise ValueError('Wrong r63 systemhook baseline')
    OUT.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=OUT) as scratch, TemporaryDirectory(dir=ROOT) as tmp:
        with ZipFile(BASE) as archive:
            archive.extractall(scratch)
        images = {p: Path(scratch) / (p + '.img') for p in build_dsu.IMAGES}
        tree = Path(tmp) / 'tree'
        nodes = erofs.extract(images['vendor'], tree)
        expected = erofs.fingerprints(nodes, tree)
        for path in perf.FILES:
            mode, uid, gid, pin, attrs, stamp = expected[path]
            if pin != perf.ORIGINAL[path]:
                raise ValueError(path)
            f = tree / path
            data = perf.patch(path, f.read_bytes())
            f.write_bytes(data)
            nodes[path] = nodes[path][0], len(data)
            expected[path] = mode, uid, gid, perf.TARGET[path], attrs, stamp
        if erofs.fingerprints(nodes, tree) != expected:
            raise ValueError('Unexpected changes')
        tar = Path(scratch) / 'vendor.tar'
        erofs.write_tar(nodes, tree, tar)
        shutil.rmtree(tree)
        image = images['vendor'] = Path(tmp) / 'vendor.img'
        subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '--workers=6',
                        '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet', image, tar], check=True)
        subprocess.run(['fsck.erofs', image], check=True)
        if erofs.fingerprints(erofs.extract(image, tree), tree) != expected:
            raise ValueError('Vendor metadata or content differs')
        print('Verified vendor paths', len(expected), 'including all SELinux labels')
        parts['vendor_a'] = {'bytes': image.stat().st_size, 'sha256': digest(image)}
        if sum((p['bytes'] + 1048575) // 1048576 for p in parts.values()) + 4 > 9216:  # DSU contains only the five dynamic images. Host DLKM stays in place.
            raise ValueError('Partition budget exceeded')
        build_dsu.build_or_verify(OUT, False, images, parts, NAME)
        record.write_text(json.dumps({'vendor_a': parts['vendor_a'], 'changes': perf.TARGET}, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--verify', action='store_true')
    main(parser.parse_args().verify)
