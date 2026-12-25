"""只使用微型 super 和本地输入，不接触设备。"""
from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import build_marble_r63 as build


class MarbleBuild(unittest.TestCase):
    def test_super(self):
        with TemporaryDirectory(dir=build.ROOT) as tmp:
            root = Path(tmp)
            images = {}
            for i, name in enumerate((*build.build_dsu.IMAGES, 'vendor_dlkm'), 1):
                images[name] = root / (name + '.img')
                images[name].write_bytes(bytes([i]) * (4096 * i))
            output = root / 'super.img'
            size = 8 * 1024**2
            production = build.lpmake_command(images, output)
            self.assertIn('super:9663676416', production)
            for slot in 'ab':
                self.assertIn(f'qti_dynamic_partitions_{slot}:9663676416', production)
            cmd = build.lpmake_command(images, output, size)
            for name, image in images.items():
                self.assertIn(f'{name}_a:readonly:{image.stat().st_size}:qti_dynamic_partitions_a', cmd)
                self.assertIn(f'{name}_b:readonly:0:qti_dynamic_partitions_b', cmd)
                self.assertIn(f'{name}_a={image}', cmd)
            subprocess.run(cmd, check=True)
            dump = subprocess.check_output(['lpdump', output], text=True)
            build.check_layout(dump, images, size)
            with self.assertRaises(ValueError):
                build.check_layout(dump.replace('system_a', 'wrong_a'), images, size)
            images['vendor'].write_bytes(bytes(4096))
            with self.assertRaises(ValueError):
                build.check_layout(dump, images, size)
            with self.assertRaises(ValueError):
                build.lpmake_command(images, output, 4 * 1024**2 + sum(p.stat().st_size for p in images.values()))

    def test_settings_overlay_plan(self):
        changes = build.PLAN['system'][0]
        apk = 'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk'
        permissions = 'system/etc/permissions/privapp-permissions-marblehook.xml'
        self.assertIn(str(Path(apk).parent), changes)
        self.assertIsNone(changes[str(Path(apk).parent)])
        self.assertEqual(changes[apk], build.hook.FILES[apk][1])
        self.assertEqual(changes[permissions], build.hook.FILES[permissions][1])

    def test_scheduler_patch_plan(self):
        self.assertEqual(build.PLAN['odm'][0], {build.sched.ODM_PROP_PATH: build.sched.ODM_PROP_TARGET})
        self.assertEqual(build.PLAN['odm'][1:], (304, 304))
        paths = {
            build.sched.SYSTEM_PROP_PATH: build.sched.SYSTEM_PROP_TARGET,
            build.framework.FRAMEWORK: build.sched.FRAMEWORK_TARGET,
            build.framework.FRAMEWORK + '.fsv_meta': build.sched.FRAMEWORK_TREE_TARGET,
        }
        for path, pin in paths.items():
            with self.subTest(path=path):
                self.assertEqual(build.PATCHES[path], pin)
                self.assertEqual(build.SYSTEM[path], pin)

    def test_plan(self):
        self.assertEqual(build.PLAN['vendor'][0], build.r61.VENDOR | {build.sched.PATH: build.sched.TARGET})
        self.assertEqual({part: row[1:] for part, row in build.PLAN.items()}, {
            'system': (34035, 33959), 'product': (191, 193),
            'system_ext': (1480, 1485), 'vendor': (5097, 5097), 'odm': (304, 304)})
        for part, (changes, original, final) in build.PLAN.items():
            nodes = build.erofs.inventory(build.BASE / (part + '.img'))
            before = {path: (node.mode, node.uid, node.gid, None, node.attrs, node.mtime)
                      for path, (node, _) in nodes.items()}
            after = build.expectation(before, part)
            self.assertEqual((len(before), len(after)), (original, final))
            self.assertEqual(before.keys() - after.keys(), build.REMOVED if part == 'system' else set())
            self.assertEqual({p: v[3] for p, v in after.items() if before.get(p) != v}, changes)
            if part in build.ADDED:
                parents = {str(parent) for p in build.ADDED[part] for parent in Path(p).parents}
                self.assertEqual(parents - before.keys(), set(build.DIRECTORIES[part]))
            for path in after.keys() - before.keys():
                if part == 'product':
                    template = build.about.OLD if path == build.about.PATH else build.r61.SYSUI_R42_PATH
                    self.assertEqual(after[path][:3], before[template][:3])
                else:
                    template = str(Path(path).parent)
                    self.assertEqual(after[path][0], 0o100644 if changes[path] else after[template][0])
                self.assertEqual(after[path][1:3], after[template][1:3])
                self.assertEqual(after[path][4:], after[template][4:])

    def test_inputs(self):
        self.assertEqual(build.digest(build.VENDOR_DLKM), build.DLKM_SHA)
        with ZipFile(build.COLOROS_REF) as ref:
            build.check_reference(ref)
            with patch.dict(build.REFERENCE, {'bin/zstd': (ref.getinfo('bin/zstd').file_size, '0' * 64)}):
                with self.assertRaisesRegex(ValueError, 'bin/zstd'):
                    build.check_reference(ref)
            for path in ['images/vbmeta.img', 'images/vbmeta_system.img']:
                self.assertEqual(ref.read(path)[120:124], b'\0\0\0\3')

    def test_split(self):
        with TemporaryDirectory(dir=build.ROOT) as tmp:
            path = Path(tmp) / 'trial.zip'
            data = bytes(range(256)) * 12288 + b'end'
            path.write_bytes(data)
            pin = sha256(data).hexdigest()
            self.assertEqual(build.split_archive(path, len(data)), {path.name: pin})
            sums = build.split_archive(path, len(data) - 1)
            pieces = [(path.parent / (path.name + suffix)).read_bytes() for suffix in ('.001', '.002')]
            self.assertEqual(len(pieces[0]), 2 << 20)
            self.assertEqual(b''.join(pieces), data)
            self.assertEqual(list(sums.values()), [pin, *(sha256(p).hexdigest() for p in pieces)])

    def run_recovery(self, root, ram='DOWN', boot='UP', slot=1, language='zh_CN', fault=''):
        payload = b'simulated super'
        pin = sha256(payload).hexdigest()
        script = build.update_binary().decode()
        self.assertNotIn('\r', script)
        self.assertIn('[ -b "$1" ]', script)
        subprocess.run(['sh', '-n'], input=script, text=True, check=True)
        (root / 'recovery.log').write_text('PageManager::LoadFileToBuffer loading filename: language ' + language)
        (root / 'keys').write_text(f'KEY_VOLUME{ram} DOWN\nKEY_VOLUME{boot} DOWN\n')
        blocks = root / 'blocks'
        blocks.mkdir()
        names = ['super', 'cust', 'boot_a', 'boot_b']
        names.extend(f'{name}_{suffix}' for name in build.FIRMWARE.split() if name != 'cust' for suffix in 'ab')
        for name in names:
            (blocks / name).write_text('old-' + name)
        if fault == 'missing':
            (blocks / 'xbl_ramdump_b').unlink()
        before = {p: p.read_bytes() for p in blocks.iterdir()}
        script = (script.replace('/dev/block/bootdevice/by-name', 'blocks')
                  .replace('/tmp/', './').replace('/data/', './')
                  .replace(str(build.SUPER_SIZE), str(len(payload))))
        if fault != 'regular':
            script = script.replace('[ -b "$1" ]', '[ -f "$1" ]')
        stubs = r'''
getevent() { head -1 keys; sed -i '1d' keys; }
getprop() {
    case "$fault:$1" in
        wrong:*|mixed:ro.build.product) echo other ;;
        unknown:*) echo ;;
        *:ro.product.vendor.device) echo marble ;;
        *) echo ;;
    esac
}
blockdev() {
    [ "$1" = --getsize64 ] || return 1
    case "$fault:$2" in
        small:blocks/super|small_boot:blocks/boot_b|small_cust:blocks/cust) echo 1 ;;
        *) echo 500000000 ;;
    esac
}
unzip() {
    command unzip "$@" || return 1
    if [ "$fault" = unzip ] && [ "$3" = super.img.zst ]; then return 1; fi
}
sync() {
    case "$fault" in
        readback) echo bad >blocks/super ;;
        copy) echo bad >blocks/boot_a ;;
    esac
}
bootctl() {
    echo "$*" >>calls
    [ "$fault" != "$1" ] || return 1
    case "$*" in
        get-current-slot) echo "$slot" ;;
        "set-active-boot-slot 0"|"is-slot-bootable 0") return 0 ;;
        *) return 1 ;;
    esac
}
'''
        if fault == 'no_bootctl':
            stubs = stubs.replace('bootctl()', 'unused()')
        if fault in ('digest', 'format'):
            pin = '0' * 64 if fault == 'digest' else 'bad'
        with ZipFile(root / 'test.zip', 'w') as archive:
            archive.writestr('super.sha256', pin + '\n')
            archive.writestr('bin/zstd', '#!/bin/sh\nzstd "$@" || exit 1\n[ "$fault" != zstd ]\n')
            raw = payload[:-1] if fault == 'short' else payload
            archive.writestr('super.img.zst', subprocess.check_output(['zstd', '-c'], input=raw))
            for part in [*build.FIRMWARE.split(), 'boot']:
                archive.writestr(f'images/{part}.img', f'images/{part}.img')
        result = subprocess.run(['sh', '-c', stubs + script, 'sh', '3', '1', 'test.zip'],
                                env={'PATH': '/usr/bin:/bin', 'slot': str(slot), 'fault': fault},
                                cwd=root, capture_output=True, text=True, timeout=5)
        calls = (root / 'calls').read_text().splitlines() if (root / 'calls').exists() else []
        self.assertIn('Marble MagicOS 11 r63', result.stdout)
        if fault:
            self.assertEqual(result.returncode, 1, result)
            self.assertNotIn('刷机完成', result.stdout)
            self.assertIn('勿重启', result.stdout)
            if fault in ('set-active-boot-slot', 'is-slot-bootable'):
                self.assertEqual(calls[-1], fault + ' 0')
            else:
                self.assertNotIn('set-active-boot-slot 0', calls)
                if fault != 'copy':
                    if fault in ('readback', 'unzip', 'zstd') or (fault == 'digest' and ram == 'DOWN'):
                        before[blocks / 'super'] = b'bad\n' if fault == 'readback' else payload
                    self.assertEqual({p: p.read_bytes() for p in blocks.iterdir()}, before)
            return
        self.assertEqual(result.returncode, 0, result)
        self.assertIn('运行内存' if language == 'zh_CN' else 'RAM:', result.stdout)
        self.assertIn('刷机完成' if language == 'zh_CN' else 'Installation complete', result.stdout)
        self.assertEqual(calls, ['get-current-slot', 'set-active-boot-slot 0', 'is-slot-bootable 0'])
        self.assertEqual((blocks / 'super').read_bytes(), payload)
        self.assertEqual(set(blocks.iterdir()), set(before))
        for name in build.FIRMWARE.split():
            for suffix in ('',) if name == 'cust' else ('_a', '_b'):
                self.assertEqual((blocks / (name + suffix)).read_text(), f'images/{name}.img')
        for suffix in 'ab':
            expected = 'images/boot.img' if boot == 'DOWN' else 'old-boot_' + ('b' if slot else suffix)
            self.assertEqual((blocks / ('boot_' + suffix)).read_text(), expected)

    def test_update_binary(self):
        for language in ('zh_CN', 'en_US'):
            for ram in ('UP', 'DOWN'):
                for boot, slot in [('UP', 0), ('UP', 1), ('DOWN', 1)]:
                    with self.subTest(language=language, ram=ram, boot=boot, slot=slot), TemporaryDirectory(dir=build.ROOT) as tmp:
                        self.run_recovery(Path(tmp), ram, boot, slot, language)

    def test_preflight_refuses_before_writes(self):
        for fault in ('wrong', 'mixed', 'unknown', 'missing', 'regular', 'small', 'small_cust',
                      'small_boot', 'no_bootctl', 'get-current-slot', 'invalid_slot', 'format'):
            with self.subTest(fault=fault), TemporaryDirectory(dir=build.ROOT) as tmp:
                self.run_recovery(Path(tmp), slot=2 if fault == 'invalid_slot' else 1, fault=fault)

    def test_write_and_activation_failures(self):
        for ram in ('UP', 'DOWN'):
            for fault in ('digest', 'readback', 'copy', 'set-active-boot-slot', 'is-slot-bootable'):
                with self.subTest(ram=ram, fault=fault), TemporaryDirectory(dir=build.ROOT) as tmp:
                    self.run_recovery(Path(tmp), ram=ram, fault=fault)
        with TemporaryDirectory(dir=build.ROOT) as tmp:
            self.run_recovery(Path(tmp), ram='UP', fault='short')
        for fault in ('unzip', 'zstd'):
            with self.subTest(fault=fault), TemporaryDirectory(dir=build.ROOT) as tmp:
                self.run_recovery(Path(tmp), fault=fault)
