"""按 r59-connect 发布报告构建 r61 五分区 DSU（人脸/触控/液态玻璃/自动亮度/QTEE防ANR + radio-touch-ims + r60 界面/去风扇）。"""
import argparse
import ctypes
from hashlib import sha256
import json
import os
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

import build_dsu
from build_marble_glass import BASE, ROOT, base_records, digest
from build_marble_r60 import POSITION, POSITION_SHA, position_payload
import marble_brightness_r61 as brightness
import marble_fan as fan
import marble_face_r61 as face
import marble_glass as glass
import marble_hwui_r61 as hwui
from marble_image import Image
import marble_qtee_r61 as qtee
import marble_services_r61 as services
import marble_touch_r61 as touch
import marble_vendor_r61 as vendor
import r46_erofs as erofs
import r46_mount
from stage_r42_product import SYSUI_R42_PATH
import verify_bridge

OUT = ROOT / 'r61-marble'
NAME = 'Marble_MagicOS11_DSU-r61-face-stability-trial.zip'

SYSTEM = {
    vendor.PLAT: vendor.TARGETS[vendor.PLAT],
    glass.PROP: glass.TARGET,
    fan.PROP: fan.TARGET,
    services.SERVICES: services.SERVICES_TARGET,
    services.SERVICES_TREE: services.SERVICES_TREE_TARGET,
    services.TELEPHONY: services.TELEPHONY_TARGET,
    services.TELEPHONY_TREE: services.TELEPHONY_TREE_TARGET,
    face.JAR: face.TARGET,
    face.TREE: face.TREE_TARGET,
    hwui.PATH: hwui.TARGET,
    touch.PATH: touch.TARGET,
    brightness.LABC_PATH: brightness.LABC_TARGET,
}
VENDOR = {
    vendor.PUBLIC: vendor.TARGETS[vendor.PUBLIC],
    vendor.POLICY: vendor.TARGET,
}
PRODUCT = {
    POSITION: POSITION_SHA,
    **brightness.DISPLAY_TARGETS,
}
SYSTEM_EXT = {
    qtee.KEYMASTER_PATH: qtee.KEYMASTER_TARGET,
    qtee.CONNECTOR_PATH: qtee.CONNECTOR_TARGET,
}


def expectation(before, part):
    expected = before.copy()
    if part == 'system':
        for path in fan.REMOVED:
            del expected[path]
        for path, target in SYSTEM.items():
            node = before[path]
            expected[path] = (*node[:3], target, *node[4:])
    elif part == 'vendor':
        for path, target in VENDOR.items():
            node = before[path]
            expected[path] = (*node[:3], target, *node[4:])
    elif part == 'system_ext':
        for path, target in SYSTEM_EXT.items():
            node = before[path]
            expected[path] = (*node[:3], target, *node[4:])
    elif part == 'product' and POSITION not in before:
        node = before[SYSUI_R42_PATH]
        expected[POSITION] = (*node[:3], POSITION_SHA, *node[4:])
        for path, target in brightness.DISPLAY_TARGETS.items():
            orig = before[path]
            expected[path] = (*orig[:3], target, *orig[4:])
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
            services.apply(tree)
            face.apply(tree)
            hwui.apply(tree)
            touch.apply(tree)
            brightness.apply_system(tree)
            vendor.apply_policy(tree, vendor.PLAT)
        elif part == 'vendor':
            vendor.apply(tree)
        elif part == 'system_ext':
            qtee.apply(tree)
        elif part == 'product':
            data = position_payload()
            with (tree / POSITION).open('xb') as f:
                f.write(data)
            nodes[POSITION] = nodes[SYSUI_R42_PATH][0], len(data)
            brightness.apply_product(tree)
        else:
            raise ValueError(part)
        erofs.write_tar(nodes, tree, tar)
        print('构建', part, flush=True)
        subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '--workers=6',
                        '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet', candidate, tar], check=True)
    with TemporaryDirectory(dir=candidate.parent) as tmp:
        count = mounted_readback(candidate, Path(tmp), expected)
    report = {
        'base_paths': len(before),
        'mounted_paths': count,
        'removed': sorted(before.keys() - expected.keys()),
        'changes': {k: v[3] for k, v in expected.items() if v != before.get(k)},
        'bytes': candidate.stat().st_size,
        'sha256': digest(candidate),
    }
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
    with TemporaryDirectory(dir=ROOT, prefix='.r61-') as tmp:
        root = Path(tmp)
        report = {}
        for part in ('product', 'vendor', 'system_ext', 'system'):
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
        verify(trial)
        if OUT.exists() or OUT.is_symlink():
            raise FileExistsError(OUT)
        publish(trial, OUT)
        print(OUT / NAME)


def publish(trial, destination):
    # 由内核在同一个操作中检查并发布。缺少原子接口时拒绝降级为覆盖改名。
    rename = ctypes.CDLL(None, use_errno=True).renameat2
    rename.argtypes = [ctypes.c_int, ctypes.c_char_p, ctypes.c_int, ctypes.c_char_p, ctypes.c_uint]
    rename.restype = ctypes.c_int
    at_fdcwd, noreplace = -100, 1
    if rename(at_fdcwd, os.fsencode(trial), at_fdcwd, os.fsencode(destination), noreplace):
        error = ctypes.get_errno()
        raise OSError(error, os.strerror(error), destination)


def check_payload(archive, part, changes, removed):
    image = Image(archive, part)
    for path, target in changes.items():
        try:
            data = image.dump(path)
        except subprocess.CalledProcessError as error:
            raise ValueError(f'{part} 文件缺失或读取失败 {path}') from error
        if sha256(data).hexdigest() != target:
            raise ValueError(f'{part} 文件摘要不符 {path}')
    # 只有上级目录成功列出且没有该项，才能证明整棵子树已删除。
    gone = set(removed)
    for path in removed:
        node = Path(path)
        if not any(str(parent) in gone for parent in node.parents):
            if node.name in image.children(str(node.parent) if node.parent != Path('.') else ''):
                raise ValueError(f'{part} 删除路径仍存在 {path}')


def verify(target=None):
    target = OUT if target is None else Path(target)
    records = base_records()
    report = json.loads((target / 'mounted-readback.json').read_text())
    plan = {'product': (PRODUCT, [], 191, 1),
            'vendor': (VENDOR, [], 5097, 0),
            'system_ext': (SYSTEM_EXT, [], 1480, 0),
            'system': (SYSTEM, sorted(fan.REMOVED), 34035, 0)}
    if not isinstance(report, dict) or report.keys() != plan.keys():
        raise ValueError('回读分区集合不符')
    for part, (changes, removed, base, added) in plan.items():
        row = report[part]
        if not isinstance(row, dict) or row.get('changes') != changes or row.get('removed') != removed:
            raise ValueError(f'{part} 回读项目不符')
        if (any(type(row.get(k)) is not int or row[k] <= 0 for k in ('base_paths', 'mounted_paths'))
                or row['base_paths'] != base or row['mounted_paths'] != base + added - len(removed)):
            raise ValueError(f'{part} 路径数量不符')
        size = row.get('bytes')
        digest_hex = row.get('sha256')
        if (type(size) is not int or size <= 0 or not isinstance(digest_hex, str)
                or len(digest_hex) != 64 or any(c not in '0123456789abcdef' for c in digest_hex)):
            raise ValueError(f'{part} 镜像摘要或大小格式不符')
        records[part + '_a'] = row
    for part, row in report.items():
        check_payload(target / NAME, part, row['changes'], row['removed'])
    build_dsu.build_or_verify(target, True, None, records, NAME)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--verify', action='store_true')
    if parser.parse_args().verify:
        verify()
    else:
        build()
