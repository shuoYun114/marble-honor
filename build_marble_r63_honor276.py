"""Vendor-only trial derived from the verified repair276 DSU."""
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
import marble_honor276 as honor
import marble_se276 as se
import r46_erofs as erofs

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'linux-dsu/r63-repair276/Marble_MagicOS11_DSU-r63-repair276-trial.zip'
OUT = ROOT / 'linux-dsu/r63-honor276'
NAME = 'Marble_MagicOS11_DSU-r63-honor276-trial.zip'


def repack(image, scratch, tree):
    nodes = erofs.extract(image, tree)
    expected = erofs.fingerprints(nodes, tree)
    for path, pin in honor.PINS.items():
        file = tree / path
        data = honor.patch(path, file.read_bytes())
        if path.endswith('.sh'):
            subprocess.run(['bash','-n'], input=data, check=True)
        file.write_bytes(data)
        nodes[path] = nodes[path][0], len(data)
        mode, uid, gid, _, attrs, stamp = expected[path]
        expected[path] = mode, uid, gid, pin, attrs, stamp
    tar = scratch / 'vendor.tar'
    erofs.write_tar(nodes,tree,tar)
    shutil.rmtree(tree)
    image.unlink()
    subprocess.run(['mkfs.erofs','--tar=f','-zlz4hc,9','-C4096','--workers=6',
                    '-T'+str(nodes['.'][0].mtime),'--preserve-mtime','--quiet',image,tar], check=True)
    subprocess.run(['fsck.erofs',image],check=True)
    if erofs.fingerprints(erofs.extract(image,tree),tree) != expected:
        raise ValueError('vendor readback failed')
    print(len(expected),'vendor paths verified including SELinux labels')


def main(verify):
    record = OUT/'honor-readback.json'
    if verify:
        parts = json.loads(record.read_text())
        build_dsu.build_or_verify(OUT, True, {}, parts, NAME)
        se.check_host(OUT/NAME)
        from inspect_marble_version import _identify
        if _identify(OUT/NAME,False)[0] != 'r63-marble-honor276':
            raise ValueError('Wrong DSU')
        from unittest.mock import patch
        import test_marble_r61_vendor as cil
        conflicts = []
        for archive in (BASE, OUT/NAME):
            def read_partition(part, path):
                return Image(archive, part).dump(path)
            cil.baseline.cache_clear()
            with patch.object(cil, 'read_policy', read_partition):
                conflicts.append(cil.check_policy('', revised=False)[0])
        if conflicts[0] != conflicts[1]:
            raise ValueError('SELinux conflict set changed')
        print('SELinux existing', len(conflicts[0]), 'added 0')
        return
    if record.exists() or (OUT/NAME).exists():
        raise FileExistsError(OUT)
    if digest(BASE) != 'e095c53da63fa798b594c025f550289e7569e80da0f47a5e4e16ba93fc468a9b':
        raise ValueError('Wrong repair276 source')
    init=Image(BASE).dump('system/etc/init/hw/init.rc')
    for group in ('graphics','vip','boost'):
        if f'mkdir /dev/cpuctl/{group}\n'.encode() not in init:
            raise ValueError(group)
    if b'/dev/cpuset/game/cgroup.procs' not in Image(BASE).dump('system/lib64/libiawared.so'):
        raise ValueError('Missing game client')
    with TemporaryDirectory(dir=OUT) as work, TemporaryDirectory(dir=ROOT) as tmp:
        with ZipFile(BASE) as z:
            z.extractall(work)
        images={p:Path(work)/(p+'.img') for p in build_dsu.IMAGES}
        repack(images['vendor'],Path(work),Path(tmp)/'tree')
        parts={p+'_a':{'bytes':f.stat().st_size,'sha256':digest(f)} for p,f in images.items()}
        original=json.loads((BASE.parent/'repair-readback.json').read_text())
        if {p for p in parts if parts[p]!=original[p]}!={'vendor_a'}:
            raise ValueError('Unexpected partition changes')
        if sum((p['bytes']+1048575)//1048576 for p in parts.values())+4>9216:
            raise ValueError('Partition budget exceeded')
        build_dsu.build_or_verify(OUT,False,images,parts,NAME)
        record.write_text(json.dumps(parts,indent=2)+'\n')


if __name__=='__main__':
    parser=argparse.ArgumentParser()
    parser.add_argument('--verify',action='store_true')
    main(parser.parse_args().verify)
