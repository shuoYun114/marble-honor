"""从 r59 原件重放 r61 补丁并叠加 r62 锁屏大时钟、人脸识别、设备改名与关于本机修复。"""
import argparse
import json
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import build_dsu
from build_marble_glass import BASE, ROOT, base_records, digest
import build_marble_r61 as r61
import inspect_marble_version as version
import marble_about_r62 as about
import marble_framework_r62 as framework
import marble_hwui_r62 as clock
import r46_erofs as erofs

OUT = ROOT / 'r62-marble'
NAME = 'Marble_MagicOS11_DSU-r62-marble-trial.zip'
SYSTEM = r61.SYSTEM | framework.TARGETS | {clock.PATH: clock.TARGET}
PRODUCT = r61.PRODUCT | {about.PATH: about.TARGET}
PLAN = {'product': (PRODUCT, 191, 193),
        'vendor': (r61.VENDOR, 5097, 5097),
        'system_ext': (r61.SYSTEM_EXT, 1480, 1480),
        'system': (SYSTEM, 34035, 34031)}


def expectation(before, part):
    expected = r61.expectation(before, part)
    if part == 'product':
        if about.PATH in before:
            raise ValueError('基线已有 r62 覆盖包')
        node = before[about.OLD]
        expected[about.PATH] = (*node[:3], about.TARGET, *node[4:])
    if part == 'system':
        for path, pin in (framework.TARGETS | {clock.PATH: clock.TARGET}).items():
            node = before[path]
            expected[path] = (*node[:3], pin, *node[4:])
    return expected


def stage(image, scratch, candidate=None):
    part = image.stem
    changes, original, final = PLAN[part]
    tree = scratch / 'tree'
    nodes = erofs.extract(image, tree)
    before = erofs.fingerprints(nodes, tree)
    expected = expectation(before, part)
    if len(before) != original or len(expected) != final:
        raise ValueError(f'{part} 路径数量不符')
    if part == 'system':
        r61.glass.apply(tree)
        r61.fan.apply(tree, nodes)
        r61.services.apply(tree)
        r61.face.apply(tree)
        r61.hwui.apply(tree)
        clock.apply(tree)
        r61.touch.apply(tree)
        r61.brightness.apply_system(tree)
        r61.vendor.apply_policy(tree, r61.vendor.PLAT)
        framework.apply(tree)
        clock.verify((tree / clock.SYSTEMUI).read_bytes(), (tree / r61.face.JAR).read_bytes(),
                     (tree / r61.hwui.PATH).read_bytes())
    elif part == 'product':
        for path, template, data in ((r61.POSITION, r61.SYSUI_R42_PATH, r61.position_payload()),
                                     (about.PATH, about.OLD, about.payload())):
            with (tree / path).open('xb') as output:
                output.write(data)
            nodes[path] = nodes[template][0], len(data)
        r61.brightness.apply_product(tree)
    elif part == 'vendor':
        r61.vendor.apply(tree)
    else:
        r61.qtee.apply(tree)

    after = erofs.fingerprints(nodes, tree)
    if after != expected or {'.', *(str(p.relative_to(tree)) for p in tree.rglob('*'))} != set(expected):
        raise ValueError(f'{part} 解包树路径、文件摘要或元数据不符')
    delta = {k: v[3] for k, v in after.items() if v != before.get(k)}
    if delta != changes:
        raise ValueError(f'{part} 变化清单不符')
    if part == 'system':
        pins = tuple(after[p][3] for p in version.FILES + version.R62_FILES)
        if pins != version.R62 + version.R62_PINS:
            raise ValueError('版本识别文件组合不符')
        print(f'解包树与 r62-marble 的 {len(pins)} 项版本摘要一致')
    print(f'{part} 核对 {original} → {final} 条路径，修改或新增 {len(delta)} 项', flush=True)
    for path in sorted(delta):
        print(f'{delta[path]}  {part}.img/{path}')
    for path in sorted(before.keys() - after.keys()):
        print(f'删除  {part}.img/{path}')
    if candidate is None:
        return
    tar = scratch / 'partition.tar'
    erofs.write_tar(nodes, tree, tar)
    subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '--workers=6',
                    '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet', candidate, tar], check=True)
    count = r61.mounted_readback(candidate, scratch, expected)
    return {'base_paths': len(before), 'mounted_paths': count, 'changes': delta,
            'removed': sorted(before.keys() - expected.keys()), 'bytes': candidate.stat().st_size,
            'sha256': digest(candidate)}


def build(*, publish=False):
    if publish and (OUT.exists() or OUT.is_symlink()):
        raise FileExistsError(OUT)
    records = base_records()
    images = {part: BASE / (part + '.img') for part in build_dsu.IMAGES}
    for part, image in images.items():
        record = records[part + '_a']
        if image.stat().st_size != record['bytes'] or digest(image) != record['sha256']:
            raise ValueError(f'r59 输入不符 {part}')
    print('r59 五分区大小和摘要一致', flush=True)
    with TemporaryDirectory(dir=ROOT, prefix='.r62-') as tmp:
        root = Path(tmp)
        report = {}
        for part in PLAN:
            image = images[part]
            candidate = root / image.name if publish else None
            with TemporaryDirectory(dir=root) as scratch:
                row = stage(image, Path(scratch), candidate)
            if digest(image) != records[part + '_a']['sha256']:
                raise ValueError(f'基线变化 {part}')
            if publish:
                images[part] = candidate
                report[part] = records[part + '_a'] = row
        if not publish:
            print('离线解包树核验通过，未生成镜像或压缩包')
            return
        trial = root / 'trial'
        build_dsu.build_or_verify(trial, False, images, records, NAME)
        (trial / 'mounted-readback.json').write_text(json.dumps(report, indent=2) + '\n')
        verify(trial)
        r61.publish(trial, OUT)
        print(OUT / NAME)


def verify(target=OUT):
    records = base_records()
    report = json.loads((target / 'mounted-readback.json').read_text())
    if not isinstance(report, dict) or report.keys() != PLAN.keys():
        raise ValueError('回读分区集合不符')
    for part, (changes, original, final) in PLAN.items():
        row = report[part]
        removed = sorted(r61.fan.REMOVED) if part == 'system' else []
        if (not isinstance(row, dict) or row.get('changes') != changes or row.get('removed') != removed
                or type(row.get('base_paths')) is not int or row['base_paths'] != original
                or type(row.get('mounted_paths')) is not int or row['mounted_paths'] != final):
            raise ValueError(f'{part} 回读项目不符')
        pin = row.get('sha256')
        if (type(row.get('bytes')) is not int or row['bytes'] <= 0 or not isinstance(pin, str)
                or len(pin) != 64 or any(c not in '0123456789abcdef' for c in pin)):
            raise ValueError(f'{part} 镜像大小或摘要不符')
        records[part + '_a'] = row
    for part, row in report.items():
        r61.check_payload(target / NAME, part, row['changes'], row['removed'])
    build_dsu.build_or_verify(target, True, None, records, NAME)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--build', action='store_true', help='终审通过后执行整包构建和发布')
    mode.add_argument('--verify', action='store_true', help='校验已发布的 r62 整包')
    mode.add_argument('--offline', action='store_true', help='只验证临时解包树（默认）')
    args = parser.parse_args()
    if args.verify:
        verify()
    else:
        build(publish=args.build)
