"""9 GiB LP 布局及回读实验。只输出离线报告，不能据此将系统写到手机。"""
from pathlib import Path
import json
from shutil import copyfileobj
from struct import unpack
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import build_marble_r60 as trial
from extract_ota import fields, extract_image
import r46_erofs as erofs
from verify_sparse import verify_sources

ROOT = trial.ROOT.parent
LUNARIS = Path('/mnt/e/MIO-KITCHEN-PREVIEW-5.0.2-WIN/lunaris')
MODULES = '53dc71d964081a1c241e76877d2242a0a0251d123455eacfb2e25c8adee0a7d4'
DSU = '5b5b732b003cc75f562cba8486d9fdca94274ffe8f97ab995cc647250d5dad78'


def modules(dest):
    with (LUNARIS / 'payload.bin').open('rb') as f:
        magic, version, size, sigsize = unpack('>4sQQI', f.read(24))
        if magic != b'CrAU' or version != 2 or size > 1 << 26:
            raise ValueError('Lunaris payload 版本不符')
        manifest = fields(f.read(size))
        part, = (record for record in map(fields, manifest[13]) if record[1][0] == b'vendor_dlkm')
        if fields(part[7][0])[2][0].hex() != MODULES:
            raise ValueError('Lunaris vendor_dlkm 清单不符')
        extract_image(f, f.tell()+sigsize, part, dest, manifest.get(3, [4096])[0])
    if trial.digest(dest) != MODULES:
        raise ValueError('内核模块摘要不符')


def compress(image, output):
    with TemporaryDirectory(dir=image.parent) as tmp:
        tree, tar = Path(tmp) / 'source', Path(tmp) / 'system.tar'
        nodes = erofs.extract(image, tree)
        before = erofs.fingerprints(nodes, tree)
        erofs.write_tar(nodes, tree, tar)
        subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,12', '-C16384', '--workers=6',
                        '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet', output, tar], check=True)
    with TemporaryDirectory(dir=image.parent) as tmp:
        tree = Path(tmp) / 'result'
        after = erofs.fingerprints(erofs.extract(output, tree, lz4_16k=True), tree)
        if before != after:
            raise ValueError('大簇 system 解包后出现内容或元数据差异')
    print('无损重压缩，逐路径确认', len(before), output.stat().st_size, flush=True)
    return len(before)


def assemble(source, result):
    target = json.loads((ROOT / 'layout/report.json').read_text())['target']
    cmd = ['lpmake', '--device-size=9663676416', '--metadata-size=65536', '--metadata-slots=3',
           '--alignment=1048576', '--virtual-ab', '--sparse', f'--output={result}']
    for group, info in target['groups'].items():
        if group != 'default':
            cmd.append(f'--group={group}:{info["maximum_bytes"]}')
    for name, image in sorted(source.items()):
        cmd += [f'--partition={name}_a:readonly:{image.stat().st_size}:qti_dynamic_partitions_a',
                f'--partition={name}_b:readonly:0:qti_dynamic_partitions_b', f'--image={name}_a={image}']
    subprocess.run(cmd, check=True)
    return verify_sources(result, ROOT, source)


def run():
    trial.verify()
    archive = trial.OUT / trial.NAME
    if trial.digest(archive) != DSU:
        raise ValueError('r60 试装包与实验基线不符')
    with TemporaryDirectory(dir=trial.ROOT, prefix='.lp-check-') as tmp:
        root = Path(tmp)
        with ZipFile(archive) as z:
            images = {part: root / f'{part}.img' for part in trial.build_dsu.IMAGES}
            for path in images.values():
                with z.open(path.name) as src, path.open('xb') as dest:
                    copyfileobj(src, dest, 8 << 20)
        module = images['vendor_dlkm'] = root / 'vendor_dlkm.img'
        modules(module)
        small = root / 'system-16k.img'
        count = compress(images['system'], small)
        images['system'] = small
        result = root / 'OFFLINE-ONLY.super.sparse.img'
        report = assemble(images, result)
        report.update(dsu_sha256=DSU, system_paths_verified=count, sparse_sha256=trial.digest(result),
                      kernel_modules='Lunaris reference', status='OFFLINE ONLY, toolbox mapping and boot unverified')
        print('六分区核对完成，尾部剩余字节', report['free_tail_bytes'])
        pending = root / 'super-offline.json'
        pending.write_text(json.dumps(report, indent=2) + '\n')
        pending.replace(trial.OUT / pending.name)


if __name__ == '__main__':
    run()
