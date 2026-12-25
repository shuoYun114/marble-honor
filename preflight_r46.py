"""非特权 r46 整分区预检，不生成挂载回读报告或发布包。"""

import argparse
from hashlib import file_digest
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory

from build_dsu import r46_baseline
from inspect_dsu_inputs import verify_image
from prepare_dsu_r18 import WORK
from r46_erofs import extract, fingerprints, repack
from stage_r46_system import EXPECTED_MODIFIED_SHA256, check_payloads, stage_system, system_plan
from verify_dsu_r18 import verify_inventories


# 只复用已完成全量预检的镜像；重新构建的 UUID 和摘要可能不同。
CANDIDATE_BYTES = 7618760704
CANDIDATE_SHA256 = 'bea5abc2265e45a07548e0c7ddb22465d4bdf1c299a8cd57ffb8b7d5753b1d43'
VARIANT_PINS = {
    'r46-avatar': (7618777088, '157b9feb7bf35e64910fc14842d793307226354e847a116928f74407628e3f29'),
    'r46-compat': (7617798144, '876afb7cbb703d1307ff482350b6b0c01150fffb6a5ad68ded486acf3fc7769f'),
}


def verify_saved_candidate(image: Path, *, release='r46'):
    if release == 'r46':
        size, digest = CANDIDATE_BYTES, CANDIDATE_SHA256
        pins = EXPECTED_MODIFIED_SHA256
    else:
        _, pins = system_plan(release)
        size, digest = VARIANT_PINS[release]
    pin = r46_baseline()[1]['system_a']
    path = WORK / f'{release}-preflight/preflight.json'
    report = json.loads(path.read_bytes())
    expected = dict(release=release, base_paths_verified=34035, added_paths=[],
                    modified_paths=sorted(pins), payload_sha256=pins)
    if (report.get('mounted_readback') is not False
            or report.get('baseline') != {key: pin[key] for key in ('bytes', 'sha256')}
            or report.get('bytes') != size
            or report.get('sha256') != digest
            or report.get('comparison') != expected):
        raise ValueError('r46 预检报告与镜像、基线或当前补丁不一致')
    verify_image(image, f'{release} system preflight', size, digest)
    if release == 'r46':
        check_payloads(image)
    else:
        check_payloads(image, release=release)


def preflight(root: Path, destination: Path, *, release='r46'):
    from functools import partial

    images, verified, _ = r46_baseline()
    return preflight_system(root, destination, release, 'r45', images['system'], verified['system_a'],
                            partial(stage_system, release=release), partial(check_payloads, release=release))


def preflight_system(root, destination, release, previous, image, system_pin, stage, check):
    """始终重读两份镜像；同目录原子落地预检结果，不生成正式挂载报告。"""
    baseline = {key: system_pin[key] for key in ('bytes', 'sha256')}
    candidate = root / 'candidate.img'
    before, after = root / 'before', root / 'after'
    # 每个临时输入在最后一次读取结束后就释放，给 mkfs.erofs 的临时数据留出空间。
    with TemporaryDirectory(dir=root) as tmp:
        build = Path(tmp)
        source = build / 'baseline.img'
        print(f'校验 {previous} 发布基线')
        shutil.copyfile(image, source)
        verify_image(source, f'{previous} system', baseline['bytes'], baseline['sha256'])
        print('按原始元数据重建归档')
        original = build / 'baseline.tar'
        nodes = repack(source, before, original)
        source.unlink()
        if len(nodes) != 34035:
            raise ValueError(f'{previous} 路径总数不符')
        print(f'应用 {release} 系统补丁')
        stage(original, build / 'candidate.tar')
        original.unlink()
        print('构建预检镜像')
        subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '-T1533657660',
                        '--preserve-mtime', '--quiet', candidate, build / 'candidate.tar'], check=True)
    subprocess.run(['fsck.erofs', '--extract', candidate], check=True)
    print('逐路径比较内容、软链接、权限、时间戳与安全属性')
    new_nodes = extract(candidate, after)
    report = verify_inventories('system', before, after, release, fingerprints(nodes, before),
                                fingerprints(new_nodes, after))
    check(candidate)
    with candidate.open('rb') as stream:
        digest = file_digest(stream, 'sha256').hexdigest()
    # 预检产物独立存放，必须再通过 verify_dsu_r18.sh 的只读挂载回读才可发布。
    with TemporaryDirectory(dir=destination.parent) as tmp:
        staging = Path(tmp) / 'preflight'
        staging.mkdir()
        saved = staging / 'system.img'
        shutil.copyfile(candidate, saved)
        verify_image(saved, f'{release} system preflight', candidate.stat().st_size, digest)
        result = dict(mounted_readback=False, baseline=baseline, bytes=saved.stat().st_size,
                      sha256=digest, comparison=report)
        (staging / 'preflight.json').write_text(json.dumps(result, indent=2) + '\n', encoding='utf-8')
        staging.rename(destination)
    print(f'预检完成：{destination}，SHA-256 {digest}')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    variants = parser.add_mutually_exclusive_group()
    variants.add_argument('--avatar', dest='release', action='store_const', const='r46-avatar',
                          help='单独预检 YOYO 无流量续跑限制候选')
    variants.add_argument('--compat', dest='release', action='store_const', const='r46-compat',
                          help='预检包含 YOYO 和第二屏视频适配的组合候选')
    parser.set_defaults(release='r46')
    args = parser.parse_args()
    run_preflight(args.release, preflight)


def run_preflight(release, build):
    if os.geteuid() == 0:
        raise SystemExit('离线预检只在普通用户下执行')
    destination = WORK / f'{release}-preflight'
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    subprocess.run([sys.executable, '-B', '-m', 'unittest', 'discover', '-q'], check=True,
                   cwd=Path(__file__).resolve().parent)
    with TemporaryDirectory(dir='/var/tmp', prefix=f'marble-{release}-preflight-') as tmp:
        if shutil.disk_usage(tmp).free < 60 << 30 or shutil.disk_usage(WORK).free < 8 << 30:
            raise OSError('预检需要 /var/tmp 至少 60 GiB，work 至少 8 GiB')
        build(Path(tmp), destination, release=release)


if __name__ == '__main__':
    main()
