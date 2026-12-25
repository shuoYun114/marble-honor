"""Build and verify the r66 five-partition DSU from local data276 inputs."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
from unittest.mock import patch
import build_dsu
from build_marble_glass import digest
from inspect_marble_version import identify
from marble_image import Image
import marble_about_r66 as about
import marble_r66 as r
import marble_se276 as se
import r46_erofs as erofs

RECORD = r.OUT / 'r66-readback.json'
OUTPUT = r.OUT / r.NAME
PARTS = {'system': r.PINS, 'product': {about.PATH: about.TARGET}, 'vendor': r.VENDOR}


def repack(part, image, scratch):
    # Use native Linux filesystem (/tmp) for EROFS extract/mkfs.erofs because ntfs3
    # returns EIO on multi-worker sparse writes; copy the finished image to /mnt/e.
    with TemporaryDirectory(prefix=f'.r66-{part}-', dir=r.ROOT) as local_tmp:
        local = Path(local_tmp)
        tree = local / 'tree'
        local_img = local / (part + '.img')
        nodes = erofs.extract(r.BASE / (part + '.img'), tree)
        expected = erofs.fingerprints(nodes, tree)
        for path, pin in PARTS[part].items():
            target = tree / path
            if part == 'product':
                if expected[about.OLD][3] != about.previous.TARGET or path in nodes:
                    raise ValueError('Unexpected About overlay')
                nodes[path] = nodes.pop(about.OLD)
                expected[path] = expected.pop(about.OLD)
                (tree / about.OLD).rename(target)
                data = about.APK.read_bytes()
            elif part == 'vendor':
                data = r.display_properties(target.read_bytes())
            else:
                data = r.system_payload(path, target.read_bytes())
            if sha256(data).hexdigest() != pin:
                raise ValueError('Unrecognized component ' + path)
            target.write_bytes(data)
            nodes[path] = nodes[path][0], len(data)
            mode, uid, gid, _, attrs, timestamp = expected[path]
            expected[path] = mode, uid, gid, pin, attrs, timestamp
        tar = local / (part + '.tar')
        erofs.write_tar(nodes, tree, tar)
        shutil.rmtree(tree)
        subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '--workers=6',
                        '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet', local_img, tar], check=True)
        tar.unlink()
        subprocess.run(['fsck.erofs', local_img], check=True)
        if erofs.fingerprints(erofs.extract(local_img, tree), tree) != expected:
            raise ValueError('Content, owner, metadata or labels changed in ' + part)
        shutil.rmtree(tree)
        shutil.copyfile(local_img, image)
        local_img.unlink()
    print(part, len(expected), 'paths verified, changes:', ', '.join(PARTS[part]))


def preflight():
    if digest(r.BASE_RECORD) != r.BASE_RECORD_SHA:
        raise ValueError('Unrecognized data276 readback')
    original = json.loads(r.BASE_RECORD.read_text())
    for part in build_dsu.IMAGES:
        image = r.BASE / (part + '.img')
        pin = original[part + '_a']
        if image.stat().st_size != pin['bytes'] or digest(image) != pin['sha256']:
            raise ValueError('Unrecognized data276 base partition ' + part)
    if identify(r.BASE) != 'r63-marble-data276':
        raise ValueError('Wrong data276 input')
    about.check_targets(Image(r.BASE))
    about.verify(about.APK)
    for file in (r.ASSETS / 'out/MarbleHookSettings.apk',
                 r.ASSETS / 'out/marblehook-builtin.apk',
                 r.ASSETS / 'out/wallet-compat.apk'):
        subprocess.run(['zipalign', '-c', '4', file], check=True)
        subprocess.run(['apksigner', 'verify', file], check=True)
    system = Image(r.BASE)
    for path, pin in r.PINS.items():
        content = r.system_payload(path, system.dump(path))
        if sha256(content).hexdigest() != pin:
            raise ValueError(path)
        if path == r.SCRIPT:
            subprocess.run(['sh', '-n'], input=content, check=True)
    print('data276 and r66 inputs verified')


def verify_image(archive):
    if identify(archive) != r.RELEASE:
        raise ValueError('Version mismatch')
    se.check_host(archive)
    import check_marble_se_api
    check_marble_se_api.check(archive)
    about.check_targets(Image(archive))
    import test_marble_r61_vendor as cil
    conflicts = []
    for source in (r.BASE, archive):
        def read_partition(part, path):
            return Image(source, part).dump(path)
        cil.baseline.cache_clear()
        with patch.object(cil, 'read_policy', read_partition):
            conflicts.append(cil.check_policy('', revised=False)[0])
    cil.baseline.cache_clear()
    if conflicts[0] != conflicts[1]:
        raise ValueError('SELinux conflict set changed')
    print('SELinux existing', len(conflicts[0]), 'added 0')


def main(verify):
    preflight()
    if verify:
        build_dsu.build_or_verify(r.OUT, True, {}, json.loads(RECORD.read_text()), r.NAME)
        verify_image(OUTPUT)
        return
    if OUTPUT.exists() or RECORD.exists():
        raise FileExistsError(r.OUT)
    r.OUT.mkdir(exist_ok=True)
    with TemporaryDirectory(dir=r.OUT) as tmp:
        scratch = Path(tmp)
        images = {p: scratch / (p + '.img') for p in build_dsu.IMAGES}
        for part in images.keys() - PARTS.keys():
            images[part].symlink_to(r.BASE / (part + '.img'))
        for part in PARTS:
            print('Repacking', part)
            repack(part, images[part], scratch)
        parts = {p + '_a': {'bytes': f.stat().st_size, 'sha256': digest(f)} for p, f in images.items()}
        original = json.loads(r.BASE_RECORD.read_text())
        if {p for p in parts if parts[p] != original[p]} != {p + '_a' for p in PARTS}:
            raise ValueError('Unexpected changed partition set')
        used = sum((p['bytes'] + 1048575) // 1048576 for p in parts.values()) + 4
        if used > 9216:
            raise ValueError('Partition budget exceeded')
        print('Read-only partitions including alignment', used, 'of 9216 MiB')
        verify_image(scratch)
        build_dsu.build_or_verify(r.OUT, False, images, parts, r.NAME)
        RECORD.write_text(json.dumps(parts, indent=2) + '\n')


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    parser.add_argument('--verify', action='store_true')
    main(parser.parse_args().verify)
