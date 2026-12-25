"""按 r59-connect 发布报告构建五分区 DSU，绝不写手机、原始镜像或现有包。"""
import argparse
from hashlib import sha256
import json
import os
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from zipfile import ZipFile

import build_dsu
from build_marble_glass import ROOT, BASE, base_records, digest
import marble_face as face
import marble_fan as fan
import marble_glass as glass
import r46_erofs as erofs
import r46_mount
from stage_r45_system import _check_source
from stage_r42_product import SYSUI_R42_PATH
import verify_bridge

OUT = ROOT / 'r60-marble'
NAME = 'Marble_MagicOS11_DSU-r60-glass-face-trial.zip'
POSITION = 'overlay/MarblePanelPositionR60.apk'
POSITION_ID = 'local.marble.port.systemui.position.r60'
CERT = '99c5ee9b67ddaefa9090a38d789366d378577a2538a0b5a39a25ca8be4d04983'
POSITION_SHA = '47bec8a5813b66ea7614fc73fe53b9deaf32c9f182126f153d1a925f5448d514'
SYSTEM = {glass.PROP: glass.TARGET, fan.PROP: fan.TARGET,
          face.JAR: face.TARGET, face.TREE: face.TREE_TARGET}


def position_payload():
    apk = ROOT.parent / 'capsule-position' / Path(POSITION).name
    with TemporaryDirectory() as tmp:
        data = apk.read_bytes()
        _check_source(data, POSITION_SHA, POSITION)
        private = Path(tmp) / apk.name
        private.write_bytes(data)
        certs = subprocess.check_output(['apksigner', 'verify', '--print-certs', private], text=True)
        if re.findall(r'certificate SHA-256 digest: ([0-9a-f]{64})$', certs, re.M) != [CERT]:
            raise ValueError('r60 位置覆盖包签名不符')
        subprocess.run(['zipalign', '-c', '4', private], check=True)
        with ZipFile(private) as z:
            if sorted(z.namelist()) != ['AndroidManifest.xml', 'resources.arsc'] or z.testzip():
                raise ValueError('r60 静态资源不符')
        resources = subprocess.check_output(['aapt2', 'dump', 'resources', private], text=True)
        if (f'Package name={POSITION_ID} ' not in resources or
                dict(re.findall(r'dimen/(\w+)\s+\(port-v36\) (\d+)\.000000px', resources)) != {
                'capsule_parent_margin_bottom': '9', 'status_bar_padding_bottom': '23', 'status_bar_padding_top': '28'}):
            raise ValueError('竖屏定位资源不符')
        return data


def expectation(before, part):
    expected = before.copy()
    if part == 'system':
        for path in fan.REMOVED:
            del expected[path]
        for path, target in SYSTEM.items():
            node = before[path]
            expected[path] = (*node[:3], target, *node[4:])
    elif part == 'product' and POSITION not in before:
        node = before[SYSUI_R42_PATH]
        expected[POSITION] = (*node[:3], POSITION_SHA, *node[4:])
    else:
        raise ValueError(part)
    return expected


def mounted_readback(candidate, scratch, expected):
    subprocess.run(['fsck.erofs', candidate], check=True)
    mp = scratch / 'mount'
    mp.mkdir()
    r46_mount.mount(candidate, mp)
    try:
        required = os.ST_RDONLY | os.ST_NOEXEC | os.ST_NODEV | os.ST_NOSUID
        if os.statvfs(mp).f_flag & required != required:
            raise ValueError('只读挂载选项不符')
        after = verify_bridge.inventory(mp, full_metadata=True)
        if expected.keys() != after.keys():
            raise ValueError(f'挂载路径不符 {expected.keys() ^ after.keys()}')
        for path, node in expected.items():
            if after[path] != node:
                raise ValueError(f'意外的内容或元数据变动 {path}')
        return len(after)
    finally:
        subprocess.run(['fusermount3', '-u', '--', mp], check=True)


def rebuild(image, candidate):
    part = image.stem
    print('提取并核对', part, flush=True)
    with TemporaryDirectory(dir=candidate.parent) as tmp:
        scratch = Path(tmp)
        tree, tar = scratch / 'tree', scratch / 'partition.tar'
        nodes = erofs.extract(image, tree)
        before = erofs.fingerprints(nodes, tree)
        expected = expectation(before, part)
        if part == 'system':
            glass.apply(tree)
            fan.apply(tree, nodes)
            face.apply(tree)
        else:
            data = position_payload()
            with (tree / POSITION).open('xb') as f:
                f.write(data)
            nodes[POSITION] = nodes[SYSUI_R42_PATH][0], len(data)
        erofs.write_tar(nodes, tree, tar)
        print('构建', part, flush=True)
        subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '--workers=6',
                        '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet', candidate, tar], check=True)
    with TemporaryDirectory(dir=candidate.parent) as tmp:
        count = mounted_readback(candidate, Path(tmp), expected)
    report = {'base_paths': len(before), 'mounted_paths': count,
              'removed': sorted(before.keys() - expected.keys()),
              'changes': {k: v[3] for k, v in expected.items() if v != before.get(k)},
              'bytes': candidate.stat().st_size, 'sha256': digest(candidate)}
    print(part, report, flush=True)
    return report


def build():
    if OUT.exists() or OUT.is_symlink():
        raise FileExistsError(OUT)
    records = base_records()
    images = {part: BASE / (part + '.img') for part in build_dsu.IMAGES}
    for part, image in images.items():
        record = records[part + '_a']
        if image.stat().st_size != record['bytes'] or digest(image) != record['sha256']:
            raise ValueError(f'r59 {part} 输入不符')
    with TemporaryDirectory(dir=ROOT, prefix='.r60-') as tmp:
        root = Path(tmp)
        report = {}
        for part in ('product', 'system'):
            image = images[part]
            candidate = root / image.name
            item = rebuild(image, candidate)
            if digest(image) != records[part + '_a']['sha256']:
                raise ValueError(f'构建期间基线变化 {part}')
            images[part] = candidate
            report[part] = records[part + '_a'] = item
        trial = root / 'trial'
        build_dsu.build_or_verify(trial, False, images, records, NAME)
        (trial / 'mounted-readback.json').write_text(json.dumps(report, indent=2) + '\n')
        if OUT.exists() or OUT.is_symlink():
            raise FileExistsError(OUT)
        trial.rename(OUT)
        print(OUT / NAME)


def verify():
    records = base_records()
    report = json.loads((OUT / 'mounted-readback.json').read_text())
    if (report['system']['changes'] != SYSTEM or report['system']['removed'] != sorted(fan.REMOVED)
            or report['product']['changes'] != {POSITION: POSITION_SHA} or report['product']['removed']):
        raise ValueError('回读项目不符')
    for part in ('product', 'system'):
        records[part + '_a'] = report[part]
    build_dsu.build_or_verify(OUT, True, None, records, NAME)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true')
    if parser.parse_args().verify:
        verify()
    else:
        build()
