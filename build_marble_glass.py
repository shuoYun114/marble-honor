"""从已验收的 r59-connect 五分区生成独立的液态玻璃 DSU 试装包。"""

import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import build_dsu
import marble_glass as glass
import r46_erofs as erofs
import r46_mount
from stage_r45_system import _check_source
import verify_bridge

ROOT = Path(__file__).resolve().parent / 'linux-dsu'
BASE = ROOT / 'r59-connect'
BASE_REPORT = ROOT / 'DSU/Marble_MagicOS11_DSU-r59-connect-trial.verification.json'
BASE_PIN = '8c38c83c08e996c26d287d798b3dda8d281f6283415fdf00005f5bcffd6d3522'
OUT = ROOT / 'r59-connect-glass'
NAME = 'Marble_MagicOS11_DSU-r59-connect-glass-trial.zip'


def digest(image):
    with image.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def base_records():
    data = BASE_REPORT.read_bytes()
    _check_source(data, BASE_PIN, BASE_REPORT.name)
    entries = json.loads(data)['entries']
    return {part + '_a': entries[part + '.img'] for part in build_dsu.IMAGES}


def check_payload(before, after):
    if before.keys() != after.keys():
        raise ValueError('系统路径集合变化')
    mode, uid, gid, data, attrs, mtime = before[glass.PROP]
    if data != glass.SOURCE:
        raise ValueError('系统属性基线不符')
    expected = before.copy()
    expected[glass.PROP] = mode, uid, gid, glass.TARGET, attrs, mtime
    for path in expected:
        if expected[path] != after[path]:
            raise ValueError(f'意外内容或元数据变动 {path}')


def repack(image, target, scratch):
    with TemporaryDirectory(dir=scratch) as work:
        tree = Path(work) / 'tree'
        tar = Path(work) / 'system.tar'
        nodes = erofs.extract(image, tree)
        before = erofs.fingerprints(nodes, tree)
        glass.apply(tree)
        erofs.write_tar(nodes, tree, tar)
        print('按原始元数据重建 system.img', flush=True)
        subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '--workers=6',
                        '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet', target, tar], check=True)
    subprocess.run(['fsck.erofs', target], check=True)
    print('只读挂载并逐路径比较内容与完整元数据', flush=True)
    mountpoint = scratch / 'mounted'
    mountpoint.mkdir()
    r46_mount.mount(target, mountpoint)
    try:
        required = os.ST_RDONLY | os.ST_NOEXEC | os.ST_NODEV | os.ST_NOSUID
        if os.statvfs(mountpoint).f_flag & required != required:
            raise ValueError('只读挂载选项不符')
        after = verify_bridge.inventory(mountpoint, full_metadata=True)
        check_payload(before, after)
    finally:
        subprocess.run(['fusermount3', '-u', '--', mountpoint], check=True)
    return len(before)


def build():
    if OUT.exists() or OUT.is_symlink():
        raise FileExistsError(OUT)
    records = base_records()
    images = {part: BASE / (part + '.img') for part in build_dsu.IMAGES}
    for part, image in images.items():
        record = records[part + '_a']
        if image.stat().st_size != record['bytes'] or digest(image) != record['sha256']:
            raise ValueError(f'分区偏离 r59 发行报告 {part}')
    with TemporaryDirectory(dir=ROOT, prefix='.glass-') as tmp:
        scratch = Path(tmp)
        candidate = scratch / 'system.img'
        inputs = records['system_a']
        print('五分区输入通过，提取 r59-connect', flush=True)
        paths = repack(images['system'], candidate, scratch)
        if digest(images['system']) != inputs['sha256']:
            raise ValueError('构建期间基线变化')
        images['system'] = candidate
        records['system_a'] = {'sha256': digest(candidate), 'bytes': candidate.stat().st_size}
        report = {'base_system_sha256': inputs['sha256'], 'base_paths_verified': paths,
                  'modified_paths': {glass.PROP: glass.TARGET}, 'system': records['system_a']}
        print(report, flush=True)
        staging = scratch / 'trial'
        build_dsu.build_or_verify(staging, False, images, records, NAME)
        (staging / 'mounted-readback.json').write_text(json.dumps(report, indent=2) + '\n')
        if OUT.exists() or OUT.is_symlink():
            raise FileExistsError(OUT)
        staging.rename(OUT)
        print(OUT / NAME)


def verify():
    records = base_records()
    report = json.loads((OUT / 'mounted-readback.json').read_text())
    if (report['base_system_sha256'] != records['system_a']['sha256']
            or report['modified_paths'] != {glass.PROP: glass.TARGET}):
        raise ValueError('回读记录不符')
    records['system_a'] = report['system']
    build_dsu.build_or_verify(OUT, True, None, records, NAME)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true')
    if parser.parse_args().verify:
        verify()
    else:
        build()
