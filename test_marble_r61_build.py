"""使用真实 EROFS、ZIP64 和独立进程检验 r61 的报告、回读及发布。"""
from copy import deepcopy
from hashlib import sha256
import json
from multiprocessing import get_context
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import build_marble_r61 as build


def compete(trial, destination, gate):
    gate.wait()
    try:
        build.publish(trial, destination)
    except FileExistsError:
        raise SystemExit(2)


class BuildTests(TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.dest = self.root / 'out'
        self.report = {}
        for part, changes, base, total in [('product', build.PRODUCT, 191, 192),
                                           ('system_ext', build.SYSTEM_EXT, 1480, 1480),
                                           ('system', build.SYSTEM, 34035, 34031),
                                           ('vendor', build.VENDOR, 5097, 5097)]:
            self.report[part] = dict(changes=changes.copy(), removed=sorted(build.fan.REMOVED) if part == 'system' else [],
                                     base_paths=base, mounted_paths=total, bytes=4096, sha256='a' * 64)

    def reject(self, data, error):
        original = build.OUT
        try:
            build.OUT = self.root
            (self.root / 'mounted-readback.json').write_text(json.dumps(data))
            with self.assertRaisesRegex(ValueError, error):
                build.verify()
        finally:
            build.OUT = original

    def test_partition_set(self):
        self.reject(dict(self.report, other={}), '分区集合')
        del self.report['vendor']
        self.reject(self.report, '分区集合')

    def test_counts(self):
        for part in self.report:
            for key in ('base_paths', 'mounted_paths'):
                for bad in (0, -1, True, 1.0, '1', None, self.report[part][key] + 1):
                    with self.subTest(part=part, key=key, bad=bad):
                        report = deepcopy(self.report)
                        report[part][key] = bad
                        self.reject(report, '路径数量')

    def test_report_bytes_and_sha256_format(self):
        for part in self.report:
            for bad_size in (None, 0, -4096, True, '4096'):
                with self.subTest(part=part, bad_size=bad_size):
                    report = deepcopy(self.report)
                    if bad_size is None:
                        del report[part]['bytes']
                    else:
                        report[part]['bytes'] = bad_size
                    self.reject(report, '镜像摘要或大小格式')
            for bad_sha in (None, '', 'A' * 64, 'g' * 64, 'a' * 63):
                with self.subTest(part=part, bad_sha=bad_sha):
                    report = deepcopy(self.report)
                    if bad_sha is None:
                        del report[part]['sha256']
                    else:
                        report[part]['sha256'] = bad_sha
                    self.reject(report, '镜像摘要或大小格式')

    def test_system_plan_contains_batch_payloads(self):
        pins = {build.hwui.PATH: build.hwui.TARGET, build.touch.PATH: build.touch.TARGET,
                build.services.SERVICES: build.services.SERVICES_TARGET,
                build.services.SERVICES_TREE: build.services.SERVICES_TREE_TARGET,
                build.brightness.LABC_PATH: build.brightness.LABC_TARGET}
        self.assertEqual(len(build.SYSTEM), 12)
        self.assertEqual(len(build.PRODUCT), 3)
        self.assertEqual(len(build.SYSTEM_EXT), 2)
        for path, digest in pins.items():
            self.assertEqual(build.SYSTEM[path], digest)
            report = deepcopy(self.report)
            del report['system']['changes'][path]
            self.reject(report, '回读项目')
        for path, digest in build.brightness.DISPLAY_TARGETS.items():
            self.assertEqual(build.PRODUCT[path], digest)
            report = deepcopy(self.report)
            del report['product']['changes'][path]
            self.reject(report, '回读项目')
        for path, digest in build.SYSTEM_EXT.items():
            report = deepcopy(self.report)
            del report['system_ext']['changes'][path]
            self.reject(report, '回读项目')

    def test_removed(self):
        self.report['system']['removed'][-1] = 'other'
        self.reject(self.report, '回读项目')

    def test_changes(self):
        for part in self.report:
            for bad in ({}, {'other': 'a' * 64}, dict.fromkeys(self.report[part]['changes'], '0' * 64)):
                with self.subTest(part=part, bad=bad):
                    report = deepcopy(self.report)
                    report[part]['changes'] = bad
                    self.reject(report, '回读项目')

    def test_real_payload(self):
        tree = self.root / 'tree'
        tree.mkdir()
        (tree / 'keep').write_bytes(b'original')
        image = self.root / 'system.img'
        subprocess.run(['mkfs.erofs', '--quiet', image, tree], check=True)
        archive = self.root / 'dsu.zip'
        with ZipFile(archive, 'w') as package, package.open(image.name, 'w', force_zip64=True) as entry:
            entry.write(image.read_bytes())
        good = {'keep': sha256(b'original').hexdigest()}
        build.check_payload(archive, 'system', good, ['gone', 'gone/item'])
        for changes, removed, error in [({'keep': '0' * 64}, [], '文件摘要'),
                                        ({'missing': good['keep']}, [], '文件缺失'),
                                        (good, ['keep'], '删除路径仍存在')]:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                build.check_payload(archive, 'system', changes, removed)

    def test_existing_destination(self):
        trial = self.root / 'trial'
        trial.mkdir()
        self.dest.mkdir()
        inode = self.dest.stat().st_ino
        with self.assertRaises(FileExistsError):
            build.publish(trial, self.dest)
        self.assertEqual(self.dest.stat().st_ino, inode)
        self.dest.rmdir()
        self.dest.symlink_to('missing')
        with self.assertRaises(FileExistsError):
            build.publish(trial, self.dest)
        self.assertTrue(trial.is_dir() and self.dest.is_symlink())

    def test_race(self):
        ctx = get_context('fork')
        gate = ctx.Barrier(2)
        trials = [self.root / str(i) for i in range(2)]
        processes = []
        for trial in trials:
            trial.mkdir()
            (trial / 'mark').write_text(trial.name)
            process = ctx.Process(target=compete, args=(trial, self.dest, gate))
            processes.append(process)
            process.start()
        for process in processes:
            process.join(10)
        codes = [p.exitcode for p in processes]
        self.assertCountEqual(codes, [0, 2])
        self.assertEqual((self.dest / 'mark').read_text(), str(codes.index(0)))
        self.assertTrue(trials[codes.index(2)].is_dir())

    def test_retained_archive_payloads_and_odm(self):
        archive = build.OUT / build.NAME
        report_path = build.OUT / 'mounted-readback.json'
        if not archive.is_file() or not report_path.is_file():
            self.skipTest('当前发布目录暂无已落盘 r61 整包或回读报告')
        data = json.loads(report_path.read_text())
        for part in data:
            build.check_payload(archive, part, data[part]['changes'], data[part]['removed'])
        odm = build.Image(archive, 'odm')
        for key in ('plat', 'system_ext', 'product'):
            path = f'etc/selinux/precompiled_sepolicy.{key}_sepolicy_and_mapping.sha256'
            self.assertEqual(odm.dump(path).strip(), b'mitsuha-hook')

    def test_initial_refusal(self):
        original = build.OUT
        try:
            build.OUT = self.root
            with self.assertRaises(FileExistsError):
                build.build()
        finally:
            build.OUT = original
