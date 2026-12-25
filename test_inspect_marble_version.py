from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
import runpy
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import inspect_marble_version as version
import preflight_radio_touch as candidate
from prepare_dsu_r18 import WORK


DENIED = b'sha256sum: /system/build.prop: Permission denied\n'
ALLOW = '--allow-missing-build-prop'


def adb_lines(release, *, omit_prop=False):
    hashes = next(key for key, name in version.VERSIONS.items() if name == release)
    return [f'{digest}  /{path}\n'.encode() for digest, path in zip(hashes, version.FILES, strict=True)
            if not omit_prop or path != 'system/build.prop']


def cli(*args):
    stdout, stderr = StringIO(), StringIO()
    with patch('sys.argv', ['inspect_marble_version.py', *args]), redirect_stdout(stdout), redirect_stderr(stderr):
        try:
            runpy.run_module('inspect_marble_version', run_name='__main__')
        except SystemExit as error:
            return error.code, stdout.getvalue(), stderr.getvalue()
    return 0, stdout.getvalue(), stderr.getvalue()


class VersionTests(unittest.TestCase):
    def test_adb_denied_build_prop_requires_explicit_partial_match(self):
        output = b''.join(adb_lines('r58-background', omit_prop=True))
        with patch.object(subprocess, 'Popen') as popen:
            process = popen.return_value.__enter__.return_value
            process.communicate.return_value = output, DENIED
            process.poll.return_value = 1
            with self.assertRaises(subprocess.CalledProcessError):
                version.identify()
            code, out, err = cli('--adb')
            self.assertEqual((code, out), (2, ''))
            self.assertIn('/system/build.prop', err)
            self.assertIn('--adb --allow-missing-build-prop', err)
            self.assertEqual(cli('--adb', ALLOW), (
                0, '部分匹配 r58-background（9/10，缺少 /system/build.prop 摘要，权限被拒绝）\n', ''))

    def test_adb_rejects_unknown_or_incomplete_results(self):
        hashes = next(key for key, label in version.VERSIONS.items() if label == 'r49-sim')
        lines = [f'{digest}  /{path}\n' for digest, path in zip(hashes, version.FILES)]
        with patch.object(version.subprocess, 'check_output') as run:
            run.return_value = ''.join(lines)
            self.assertEqual(version.identify(), 'r49-sim')
            self.assertEqual(run.call_args.args[0][:4], ['adb', 'shell', '-T', 'sha256sum'])
            for bad in (lines[:-1], lines[::-1], ['unavailable'], [lines[0].replace(hashes[0], '0' * 64), *lines[1:]]):
                run.return_value = ''.join(bad)
                with self.assertRaises(ValueError):
                    version.identify()

    def test_distinguish_tree_and_reject_mixed_payloads(self):
        self.assertIn('system/framework/services.jar.fsv_meta', version.FILES)
        self.assertIn('system/build.prop', version.FILES)
        self.assertIn('system/framework/hnTelephony-common.jar', version.FILES)
        self.assertIn('system/framework/telephony-common.jar.fsv_meta', version.FILES)
        keys = {name: values for values, name in version.VERSIONS.items()}
        for earlier, later, path in [('r47-window', 'r48-blur', 'system/build.prop'),
                                     ('r49-sim', 'r50-tree', 'system/framework/services.jar.fsv_meta')]:
            changes = [p for p, x, y in zip(version.FILES, keys[earlier], keys[later], strict=True) if x != y]
            self.assertEqual(changes, [path])

    def test_card_requires_jar_and_tree(self):
        versions = {name: values for values, name in version.VERSIONS.items()}
        original, candidate = versions['r50-tree'], versions['r51-card']
        changes = [i for i, pair in enumerate(zip(original, candidate, strict=True)) if pair[0] != pair[1]]
        self.assertEqual({version.FILES[i] for i in changes}, set(version.card.PINS))
        for i in changes:
            mixed = list(original)
            mixed[i] = candidate[i]
            self.assertNotIn(tuple(mixed), version.VERSIONS)

    def test_radio_touch_fingerprint(self):
        base = next(key for key, name in version.VERSIONS.items() if name == 'r58-background')
        pins = candidate.system_plan()[1]
        self.assertEqual(len(pins), 5)
        for mask in range(1 << len(pins)):
            with self.subTest(mask=mask):
                values = dict(zip(version.FILES, base, strict=True))
                for bit, (path, digest) in enumerate(pins.items()):
                    if mask & (1 << bit):
                        values[path] = digest
                rows = ''.join(f'{values[path]}  /{path}\n' for path in version.FILES)
                with patch.object(version.subprocess, 'check_output', return_value=rows):
                    if mask == 0:
                        self.assertEqual(version.identify(), 'r58-background')
                    elif mask == (1 << len(pins)) - 1:
                        self.assertEqual(version.identify(), 'radio-touch')
                    else:
                        with self.assertRaisesRegex(ValueError, '框架组合未知'):
                            version.identify()

    def test_ims_mapping_fingerprint(self):
        base = next(key for key, name in version.VERSIONS.items() if name == 'radio-touch')
        original = dict(zip(version.FILES, base, strict=True))
        updated = original | candidate.system_plan('radio-touch-ims')[1]
        changed = [path for path in version.FILES if original[path] != updated[path]]
        self.assertCountEqual(changed, [candidate.phone.PATH, candidate.phone.TREE])
        for path in changed:
            mixed = updated | {path: original[path]}
            self.assertNotIn(tuple(mixed.values()), version.VERSIONS)
        self.assertEqual(version.VERSIONS.get(tuple(updated.values())), 'radio-touch-ims')

    def test_retained_images(self):
        if not candidate.IMAGE.is_file():
            self.skipTest('需要 r58 系统镜像')
        self.assertEqual(version.identify(candidate.IMAGE), 'r58-background')
        for release in (candidate.RELEASE, candidate.MAPPING_RELEASE):
            image = candidate.IMAGE.parent.parent / (release + '-preflight/system.img')
            if image.is_file():
                with self.subTest(release=release):
                    self.assertEqual(version.identify(image), release)

    def test_published_frameworks(self):
        for release in ('r46-compat', 'r47-window', 'r48-blur', 'r49-sim', 'r50-tree'):
            expected = release
            with self.subTest(release=release):
                image = WORK / (release + '-trial/system.img')
                if not image.is_file():
                    self.skipTest('未保留该版镜像')
                self.assertEqual(version.identify(image), expected)

    def test_partial_cannot_choose_between_versions_or_hide_mismatch(self):
        for release in ('r47-window', 'r58-background'):
            output = b''.join(adb_lines(release, omit_prop=True))
            if release == 'r58-background':
                output = output[output.index(b'\n')+1:]
            error = subprocess.CalledProcessError(1, 'sha256sum', output, DENIED)
            with patch.object(subprocess, 'check_output', side_effect=error):
                with self.assertRaises(ValueError):
                    version._identify(None, True)

    def test_r60_requires_face_and_tree(self):
        first = list(version.R59)
        first[version.PROP_INDEX] = version.marble_glass.TARGET
        new = (version.marble_face.TARGET, version.marble_face.TREE_TARGET)
        old = next(iter(version.MAGIC_PINS))
        for pair in (new, old, (new[0], old[1]), (old[0], new[1])):
            with self.subTest(pair=pair), patch.object(version, 'adb_digests', side_effect=[tuple(first), pair]):
                if pair == new:
                    self.assertEqual(version.identify(), 'r60-glass-face')
                elif pair == old:
                    self.assertEqual(version.identify(), 'r59-connect-glass')
                else:
                    with self.assertRaises(ValueError): version.identify()
        first.pop(version.PROP_INDEX)
        with patch.object(version, 'adb_digests', side_effect=[tuple(first), new]):
            self.assertEqual(version._identify(None, True), ('r60-glass-face', True, 12))
        with patch.object(version, 'adb_digests', side_effect=[tuple(first), old]):
            with self.assertRaises(ValueError): version._identify(None, True)

    def test_r61_requires_all_updated_files(self):
        pins = version.R61_PINS
        with patch.object(version, 'adb_digests', side_effect=[version.R61, pins]) as digests:
            self.assertEqual(version.identify(), 'r61-marble')
            self.assertEqual(digests.call_args.args[0], ['/' + path for path in version.R61_FILES])
        for i in range(len(pins)):
            wrong = pins[:i] + ('0' * 64,) + pins[i+1:]
            with self.subTest(path=version.R61_FILES[i]):
                with patch.object(version, 'adb_digests', side_effect=[version.R61, wrong]):
                    with self.assertRaises(ValueError):
                        version.identify()
        for i in (0, 1, version.FILES.index(version.tree.PATH)):
            mixed = version.R61[:i] + (version.R61_PREVIOUS[i],) + version.R61[i+1:]
            with self.subTest(path=version.FILES[i]):
                with patch.object(version, 'adb_digests', return_value=mixed):
                    with self.assertRaises(ValueError):
                        version.identify()
        i = version.PROP_INDEX
        with patch.object(version, 'adb_digests', side_effect=[version.R61[:i] + version.R61[i+1:], pins]):
            self.assertEqual(version._identify(None, True), ('r61-marble', True, 14))

    def test_r62_requires_matching_jars_trees_and_retained_pins(self):
        keys, extra = version.R62, version.R62_PINS
        self.assertEqual([p for p, a, b in zip(version.FILES, keys, version.R61, strict=True) if a != b],
                         ['system/framework/services.jar', 'system/framework/services.jar.fsv_meta'])
        hwui_idx = version.R62_FILES.index(version.marble_hwui_r62.PATH)
        self.assertEqual(extra[hwui_idx], version.marble_hwui_r62.TARGET)
        self.assertNotEqual(extra[hwui_idx], version.marble_hwui_r61.TARGET)
        r61_hwui_mixed = extra[:hwui_idx] + (version.marble_hwui_r61.TARGET,) + extra[hwui_idx + 1:]
        with patch.object(version, 'adb_digests', side_effect=[keys, r61_hwui_mixed]):
            with self.assertRaises(ValueError):
                version.identify()
        with patch.object(version, 'adb_digests', side_effect=[keys, extra]) as digests:
            self.assertEqual(version._identify(None, False), ('r62-marble', False, 16))
            self.assertEqual(digests.call_args.args[0][-2:], ['/system/framework/framework.jar',
                                                            '/system/framework/framework.jar.fsv_meta'])
        i = version.PROP_INDEX
        with patch.object(version, 'adb_digests', side_effect=[keys[:i] + keys[i+1:], extra]):
            self.assertEqual(version._identify(None, True), ('r62-marble', True, 16))
        for i in range(16):
            mixed = list(keys + extra)
            mixed[i] = '0' * 64
            with self.subTest(index=i), patch.object(version, 'adb_digests',
                                                      side_effect=[tuple(mixed[:10]), tuple(mixed[10:])]):
                with self.assertRaises(ValueError):
                    version.identify()

    def test_previous_r61_label(self):
        with patch.object(version, 'adb_digests', side_effect=[version.R61_PREVIOUS, version.R61_PINS[:2]]):
            self.assertEqual(version.identify(), 'r61-marble（上一版）')
        with patch.object(version, 'adb_digests', side_effect=[version.R61_TRIAL_V2, version.R61_TRIAL_V2_PINS]):
            self.assertEqual(version.identify(), 'r61-marble（二测版）')
        r61_dir = candidate.IMAGE.parent.parent / 'r61-marble'
        for archive in r61_dir.glob('*.zip'):
            if archive.is_file():
                self.assertIn(version.identify(archive), ('r61-marble', 'r61-marble（二测版）'))

    def test_revision_requires_both_pins(self):
        previous = ('742fa9b0cd60d79c13e88664e4f8abd5d7276ad1ecd1b9734333b67d19da77f8',
                    '7e244d258c8d664e07422c04a027fa73192849de7df66e0e9feb8233f9d15c45')
        current = (version.marble_face_r61.TARGET, version.marble_face_r61.TREE_TARGET)
        self.assertEqual(version.MAGIC_PINS[previous], 'r61-旧包')
        self.assertEqual(version.MAGIC_PINS[current], 'r61')
        self.assertNotIn((current[0], previous[1]), version.MAGIC_PINS)
        self.assertNotIn((previous[0], current[1]), version.MAGIC_PINS)

    def test_r63_data_nfc_release_is_atomic(self):
        pins = version.R63_UPDATE_PINS
        for base, extra, name in (
                (version.R63_ORIGINAL, version.R63_PINS, 'r63-marble-original'),
                (version.R63, version.R63_PINS, 'r63-marble'),
                (version.R63, pins, 'r63-marble-data-nfc')):
            with patch.object(version, 'adb_digests', side_effect=[base, extra]):
                self.assertEqual(version.identify(), name)
        changes = {path for path, old, new in zip(version.R63_FILES, version.R63_PINS, pins, strict=True)
                   if old != new}
        self.assertEqual(changes, {'system/lib64/libmarblehook.so',
            'system/framework/marblehook/marblehook-core.dex',
            'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk',
            'system/framework/marblehook/wallet-compat.apk', 'system/app/WalletCompat/WalletCompat.apk'})
        for path in changes:
            i = version.R63_FILES.index(path)
            mixed = pins[:i] + (version.R63_PINS[i],) + pins[i+1:]
            with self.subTest(path=path), patch.object(version, 'adb_digests', side_effect=[version.R63, mixed]):
                with self.assertRaises(ValueError):
                    version.identify()

    def test_r63_requires_new_hook_and_wallet_pins(self):
        expected = {
            'system/lib64/liblsplant.so':
                'b6833be29c3eb3bdfff3f3934057d1e6a1ea2a10e968ec8c873524259ee36a93',
            'system/lib64/libmarblehook.so':
                '7ed8ecf892e006308f1f5a6b88fafea75557389e115b6365c064c2dd24a47ade',
            'system/framework/marblehook/marblehook-core.dex':
                '83c3eee5b1f1c9a9c1caa40c37980cbbdbfa68517d366ba147b71260c8090b91',
            'system/framework/marblehook/marblehook-builtin.apk':
                '8ee15eb23a62e5f04bc911a7aed30c3e5ea60c870474b427215ae8cc77d5582f',
            'system/app/WalletCompat/WalletCompat.apk':
                '02f616718119467c76ee1a2f95934ac10a591781e42fe9ef72144ac59f516fc3',
            'system/priv-app/SyhxMiuiTSM/MITSMClient.apk':
                'b54d9c4594a9b586fccbda23d88084f59e5f06e61d44946b604087991c8bb7f2',
        }
        hook, wallet = version.marble_hook_r63, version.marble_wallet_r63
        base = dict(zip(version.FILES, version.R63, strict=True))
        self.assertEqual(base['system/framework/services.jar'],
                         'ad70bfaa459d45dbafacaeb363579efe7c23f8096512467a5c3f47112c6eefa3')
        self.assertEqual(base['system/framework/services.jar.fsv_meta'],
                         '443547fb9ad7f7356776ff2b675a6bfc8edeb782754522787142b9a1e1b913f6')
        self.assertEqual(len(version.R63_FILES), len(version.R63_PINS))
        self.assertEqual(len(set(version.R63_FILES)), len(version.R63_FILES))
        pins = dict(zip(version.R63_FILES, version.R63_PINS, strict=True))
        for path, pin in expected.items():
            with self.subTest(path=path):
                self.assertIn(path, version.R63_FILES)
                self.assertEqual(pins[path], pin)
        self.assertEqual(hook.FILES['system/framework/marblehook/marblehook-core.dex'][1],
                         expected['system/framework/marblehook/marblehook-core.dex'])
        self.assertEqual(hook.FILES['system/framework/marblehook/marblehook-builtin.apk'][1],
                         expected['system/framework/marblehook/marblehook-builtin.apk'])
        self.assertEqual(wallet.FILES['system'][wallet.HOOK][1],
                         expected['system/app/WalletCompat/WalletCompat.apk'])
        self.assertEqual(wallet.FILES['system'][wallet.TSM][1],
                         expected['system/priv-app/SyhxMiuiTSM/MITSMClient.apk'])

    def test_r63_requires_settings_apk_and_permissions_pins(self):
        settings_apk = 'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk'
        permissions = 'system/etc/permissions/privapp-permissions-marblehook.xml'
        for path in (settings_apk, permissions):
            with self.subTest(path=path):
                self.assertIn(path, version.R63_FILES)
        self.assertEqual(version.R63_FILES[-2:], (settings_apk, permissions))
        hook = version.marble_hook_r63
        self.assertEqual(hook.SETTINGS_APK, settings_apk)
        self.assertEqual(hook.SETTINGS_PERMISSIONS, permissions)
        pins = dict(zip(version.R63_FILES, version.R63_PINS, strict=True))
        self.assertEqual(pins[permissions],
                         '33489b9e6f2c0006b8d0dc1bee7f033e1bf685140998f5f856264847c7a38329')
        self.assertEqual(pins[settings_apk], hook.FILES[settings_apk][1])
        self.assertEqual(pins[permissions], hook.FILES[permissions][1])

    def test_r62_pins_unchanged(self):
        self.assertEqual(version.R62, (
            '814a07b5cfc04f86db9741174b7e8a7ff12daa8d75e289892ed5a17a41937633',
            'e42244be6ffbee50eccc74bb9eefe9ca6d26334b3fbfad52b2bacbdc09b47015',
            '5f6e2cf79ea3f4b3d23f5be34260764d3a8bb006481e3642042f4fdfd48ba325',
            '0c000ac1cf0afafa0ed0495216ba8089b959a296072248e5fc64807389f53776',
            'b18014c27daf41eeab728cd12d460e594e263487598eea63674c496f6b75cb8d',
            'df7d7b98965b43a04b80c01fea62f07a1f89e8269838cc785c842e4b8a070643',
            '73661637ed5b5cedd2a56f62ff275ab4a8fca5d87a1dfac2f3d4bf1a7f4a0769',
            '9f3b420f892cd274b75a8d3b1b42ca8ec2d93b69549dc10bdfc2a7e5b6f29b52',
            '3756e9849b769fdeacdd7ade532df480323ce0a560c8772b5a90297018904ab4',
            '715efa0336cb1d947060816c46cbd0ba8b912659d40142904d689ab1b0f476e5'))
        self.assertEqual(version.R62_FILES, (
            'system/framework/framework-magic.jar',
            'system/framework/framework-magic.jar.fsv_meta',
            'system/lib64/libhwui.so',
            'product_h/etc/xml/lcd/LABCConfig.xml',
            'system/framework/framework.jar',
            'system/framework/framework.jar.fsv_meta'))
        self.assertEqual(version.R62_PINS, (
            'e5974f919d0a4b446c74cb31a27ae41d824c659f752d3f54133e4c121e1724d3',
            'bb9e66e6ab2c0b4eb34c6fb32798a53fa80b60212bc239ed4650c7d9c3f26906',
            '1bbe0eaa4e551ff291ecb326d6684056401ef447197b05db79db8ca6b020b927',
            '58871e53c8c6f4f31583309176eefa41f3c9eb3d02ba9efc75d2f8a61b3b0466',
            '1c1fc25fcab6b8441cffb6fed05dea4624e941444ff54f55b07399149c0f3b35',
            'bc661be3a2e26d68a6c7250b25168ab87eb5c9b3d499ec2e1651dabe64fb7920'))

    def test_r63_scheduler_pins(self):
        base = dict(zip(version.FILES, version.R63, strict=True))
        self.assertEqual(base[version.sched.SYSTEM_PROP_PATH], version.sched.SYSTEM_PROP_TARGET)
        self.assertNotEqual(base[version.sched.SYSTEM_PROP_PATH],
                            version.marble_region_r63.TARGETS[version.sched.SYSTEM_PROP_PATH])
        framework_idx = version.R62_FILES.index(version.r62.FRAMEWORK)
        self.assertEqual(version.R63_FILES[framework_idx], version.r62.FRAMEWORK)
        self.assertEqual(version.R63_FILES[framework_idx + 1], version.r62.FRAMEWORK + '.fsv_meta')
        self.assertEqual(version.R63_PINS[framework_idx], version.sched.FRAMEWORK_TARGET)
        self.assertEqual(version.R63_PINS[framework_idx + 1], version.sched.FRAMEWORK_TREE_TARGET)
        self.assertEqual(version.R63_PINS[:4], version.R62_PINS[:4])

    def test_r63_image_reads_all_pins(self):
        paths = version.FILES + version.R63_FILES
        pins = dict(zip(paths, version.R63 + version.R63_PINS, strict=True))
        self.assertEqual(len(pins), 30)
        with TemporaryDirectory() as tmp, \
                patch.object(version, 'Image') as image, patch.object(version, 'sha256') as digest:
            root = Path(tmp)
            zip_path = root / 'dsu.zip'
            zip_path.write_bytes(b'zip')
            image.return_value.dump.side_effect = lambda path: path
            digest.return_value.hexdigest.side_effect = lambda: pins[digest.call_args.args[0]]
            self.assertEqual(version.identify('system.img'), 'r63-marble')
            self.assertEqual([call.args[0] for call in image.return_value.dump.call_args_list], list(paths))
            # Zip requires both vendor scheduler and odm build.prop pins.
            pins[version.sched.PATH] = version.sched.TARGET
            pins[version.sched.ODM_PROP_PATH] = version.sched.ODM_PROP_TARGET
            self.assertEqual(version._identify(zip_path, False), ('r63-marble', False, 32))
            calls = [call.args for call in image.call_args_list]
            self.assertIn((zip_path, 'vendor'), calls)
            self.assertIn((zip_path, 'odm'), calls)
            pins[version.sched.PATH] = version.sched.SOURCE
            with self.assertRaisesRegex(ValueError, 'vendor'):
                version.identify(zip_path)
            pins[version.sched.PATH] = version.sched.TARGET
            pins[version.sched.ODM_PROP_PATH] = version.sched.ODM_PROP_SOURCE
            with self.assertRaisesRegex(ValueError, 'odm'):
                version.identify(zip_path)
            pins[version.sched.ODM_PROP_PATH] = version.sched.ODM_PROP_TARGET
            # A directory containing odm.img is checked too; a directory without it is not.
            vendor_only = root / 'vendor-only'
            vendor_only.mkdir()
            (vendor_only / 'vendor.img').write_bytes(b'')
            (vendor_only / 'system.img').write_bytes(b'')
            self.assertEqual(version._identify(vendor_only, False), ('r63-marble', False, 31))
            with_odm = root / 'with-odm'
            with_odm.mkdir()
            for name in ('system.img', 'vendor.img', 'odm.img'):
                (with_odm / name).write_bytes(b'')
            self.assertEqual(version._identify(with_odm, False), ('r63-marble', False, 32))
            self.assertIn((with_odm, 'odm'), [call.args for call in image.call_args_list])
            dsu_dir = root / 'dsu-dir'
            dsu_dir.mkdir()
            dsu = dsu_dir / 'Marble_MagicOS11_DSU-r63-marble-trial.zip'
            dsu.write_bytes(b'zip')
            self.assertEqual(version._identify(dsu_dir, False), ('r63-marble', False, 32))
            self.assertIn((dsu, 'odm'), [call.args for call in image.call_args_list])
            # Bare system image stays pinned to the 30 framework/property files.
            bare = root / 'bare'
            bare.mkdir()
            (bare / 'system.img').write_bytes(b'')
            before_calls = len(image.call_args_list)
            self.assertEqual(version._identify(bare, False), ('r63-marble', False, 30))
            self.assertTrue(all(len(call.args) == 1 for call in image.call_args_list[before_calls:]))
            # A bad pin in any of the 30 recorded files still fails.
            pins[version.marble_wallet_r63.CONFIG] = '0' * 64
            with self.assertRaises(ValueError):
                version.identify('system.img')

    def test_r63_incomplete_data(self):
        i = version.PROP_INDEX
        missing = version.R63[:i] + version.R63[i+1:]
        cases = [(missing, version.R63_PINS), (version.R63, version.R62_PINS)]
        cases.extend((version.R63, version.R63_PINS[:j] + version.R63_PINS[j+1:])
                     for j in range(len(version.R63_PINS)))
        for base, extra in cases:
            with patch.object(version, 'adb_digests', side_effect=[base, extra]), self.assertRaises(ValueError):
                version._identify(None, True)

    def test_r63_requires_all_30_pins(self):
        base, extra = version.R63, version.R63_PINS
        r62_pins = dict(zip(version.R62_FILES, version.R62_PINS, strict=True))
        r63_pins = dict(zip(version.R63_FILES, extra, strict=True))
        changed = {path: new for path, old, new in zip(version.FILES, version.R62, base, strict=True)
                   if old != new}
        changed.update({path: new for path, new in r63_pins.items()
                        if path in r62_pins and r62_pins[path] != new})
        changed.update(zip(version.R63_FILES[len(version.R62_FILES):][:2], extra[len(version.R62_PINS):][:2]))
        expected = (version.marble_region_r63.TARGETS |
                    version.marble_wallet_r63.SERVICES_TARGETS |
                    {version.sched.SYSTEM_PROP_PATH: version.sched.SYSTEM_PROP_TARGET,
                     version.r62.FRAMEWORK: version.sched.FRAMEWORK_TARGET,
                     version.r62.FRAMEWORK + '.fsv_meta': version.sched.FRAMEWORK_TREE_TARGET})
        self.assertEqual(changed, expected)
        self.assertEqual(extra[:4], version.R62_PINS[:4])
        self.assertEqual(extra[4:len(version.R62_PINS)],
                         (version.sched.FRAMEWORK_TARGET, version.sched.FRAMEWORK_TREE_TARGET))
        with patch.object(version, 'adb_digests', side_effect=[base, extra]) as read:
            self.assertEqual(version._identify(None, False), ('r63-marble', False, 30))
            self.assertEqual(read.call_args.args[0], ['/' + path for path in version.R63_FILES])
        for i, path in enumerate(version.FILES + version.R63_FILES):
            mixed = list(base + extra)
            mixed[i] = '0' * 64
            responses = [tuple(mixed[:len(base)]), tuple(mixed[len(base):])]
            with self.subTest(path=path), patch.object(version, 'adb_digests', side_effect=responses):
                with self.assertRaises(ValueError):
                    version.identify()
