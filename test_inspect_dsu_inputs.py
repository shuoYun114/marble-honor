"""Check component discovery in the offline scanner."""
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
from subprocess import CompletedProcess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from inspect_dsu_inputs import (
    IMS_PACKAGE, R16_REPORT, camera_manifest_requirements, camera_split_requirements,
    compare_ims_packages, compare_vendor_dolby,
    find_candidates, image_pins, ims_service_declarations, leica_library_preflight,
    load_json, package_leica_candidate, r16_library_file_status, summarize_leica_candidates,
)


EFFECTS = '''<audio_effects_conf xmlns="http://schemas.android.com/audio/audio_effects_conf/v2_0"
        xmlns:xi="http://www.w3.org/2001/XInclude">
    <libraries>
        <library name="dap_mod" path="libswdap.so" />
        <library name="dap" path="/vendor/lib64/soundfx/libhwdap.so" />
        <library name="bundle" path="libbundlewrapper.so" />
    </libraries>
    <effects>
        <effect name="dap_mod" library="dap_mod" uuid="9D4921DA-8225-4F29-AEFA-39537A04BCAA" />
        <effect name="dap" library="dap" uuid="9d4921da-8225-4f29-aefa-39537a04bcaa" />
        <effect name="vqe" library="vqe" uuid="64a0f614-7fa4-48b8-b081-d59dc954616f" />
        <effect name="bassboost" library="bundle" uuid="14804144-a5ee-4d24-aa88-0002a5d5c51b" />
    </effects>
    <xi:include href="audio_effects_base.xml" />
</audio_effects_conf>'''


class CameraInventoryTest(unittest.TestCase):
    def test_discovers_renamed_camera_and_leica_assets_in_generic_apk(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            apks = {
                'app/AlphaCamera/AlphaCamera.apk': 'assets/default.png',
                'app/PhotoTools/base.apk': 'assets/Leica/portrait.dat',
                'app/PhotoTools/split_config.arm64_v8a.apk': 'lib/arm64-v8a/libLeica.so',
                'app/PhotoTools/split_config.zh.apk': 'assets/default.png',
                'app/Lens/base.apk': 'assets/default.png',
                'app/Lens/split_styles.apk': 'assets/Leica/monochrome.dat',
                'app/Lens/unrelated.apk': 'assets/default.png',
                'app/Standalone/split_styles.apk': 'assets/Leica/monochrome.dat',
                'app/PhotoStudio/PhotoStudio.apk': 'assets/default.png',
                'app/PhotoStudio/split_styles.apk': 'assets/Leica/portrait.dat',
                'app/PhotoStudio/split_config.zh.apk': 'assets/default.png',
                'app/Ambiguous/Ambiguous.apk': 'assets/default.png',
                'app/Ambiguous/Extra.apk': 'assets/default.png',
                'app/Ambiguous/split_styles.apk': 'assets/Leica/portrait.dat',
                'app/Other/base.apk': 'assets/default.png',
                'app/Other/split_config.zh.apk': 'assets/default.png',
                'app/MarkerDirectory/base.apk': 'assets/Leica/',
            }
            for relative, entry in apks.items():
                path = root / relative
                path.parent.mkdir(parents=True, exist_ok=True)
                with ZipFile(path, 'w') as archive:
                    archive.writestr(entry, b'')
            (root / 'app/Other/bad.apk').write_bytes(b'bad zip')

            entries = find_candidates(root, 'a33_product', {})['camera']
            self.assertEqual({entry['path']: entry.get('leica_archive_entries', []) for entry in entries}, {
                '/app/AlphaCamera/AlphaCamera.apk': [],
                '/app/PhotoTools/base.apk': ['assets/Leica/portrait.dat'],
                '/app/PhotoTools/split_config.arm64_v8a.apk': ['lib/arm64-v8a/libLeica.so'],
                '/app/PhotoTools/split_config.zh.apk': [],
                '/app/Lens/base.apk': [],
                '/app/Lens/split_styles.apk': ['assets/Leica/monochrome.dat'],
                '/app/Standalone/split_styles.apk': ['assets/Leica/monochrome.dat'],
                '/app/PhotoStudio/PhotoStudio.apk': [],
                '/app/PhotoStudio/split_styles.apk': ['assets/Leica/portrait.dat'],
                '/app/PhotoStudio/split_config.zh.apk': [],
                '/app/Ambiguous/split_styles.apk': ['assets/Leica/portrait.dat'],
            })
            groups = {entry['path']: entry['leica_candidate_base_apk'] for entry in entries
                      if 'leica_candidate_base_apk' in entry}
            self.assertEqual(groups, {
                '/app/PhotoTools/base.apk': '/app/PhotoTools/base.apk',
                '/app/PhotoTools/split_config.arm64_v8a.apk': '/app/PhotoTools/base.apk',
                '/app/PhotoTools/split_config.zh.apk': '/app/PhotoTools/base.apk',
                '/app/Lens/base.apk': '/app/Lens/base.apk',
                '/app/Lens/split_styles.apk': '/app/Lens/base.apk',
                '/app/PhotoStudio/PhotoStudio.apk': '/app/PhotoStudio/PhotoStudio.apk',
                '/app/PhotoStudio/split_styles.apk': '/app/PhotoStudio/PhotoStudio.apk',
                '/app/PhotoStudio/split_config.zh.apk': '/app/PhotoStudio/PhotoStudio.apk',
            })


class LeicaSummaryTest(unittest.TestCase):
    def test_ranks_coherent_sets_by_numeric_version_and_keeps_ties(self):
        package = 'com.example.camera'
        signer = '1' * 64

        def apk(path, version, **extra):
            return {'path': path, 'package': package, 'version_code': version,
                    'signer_cert_sha256': [signer], **extra}

        marker = {'leica_archive_entries': ['assets/Leica/portrait.dat']}
        newer = '/app/New/base.apk'
        broken = '/app/Broken/base.apk'
        missing = '/app/Missing/base.apk'
        images = {
            'a33_system': {'components': {'camera': [
                apk('/app/Old.apk', '9', **marker),
                apk('/app/NoMarker.apk', '99'),
                apk(newer, '10', **marker),
                apk('/app/New/split_arm64.apk', '10', split_name='config.arm64_v8a',
                    leica_candidate_base_apk=newer),
                apk(broken, '11', **marker),
                {**apk('/app/Broken/split_arm64.apk', '11', split_name='config.arm64_v8a',
                       leica_candidate_base_apk=broken), 'signer_cert_sha256': ['2' * 64]},
                apk(missing, '12', **marker),
                {**apk('/app/Missing/split_arm64.apk', '12', split_name='config.arm64_v8a',
                       leica_candidate_base_apk=missing), 'signer_cert_sha256': []},
                apk('/app/Standalone/split_styles.apk', '13', split_name='styles', **marker),
            ]}},
            'a33_product': {'components': {'camera': [apk('/app/SameVersion.apk', '10', **marker)]}},
            'r16_system': {'components': {'camera': [apk('/app/Port.apk', '20', **marker)]}},
        }
        result = summarize_leica_candidates(images)
        ranked = result['highest_version_code_by_package'][package]
        self.assertEqual(ranked['version_code'], '10')
        self.assertEqual(ranked['candidates'], [
            {'image': 'a33_product', 'base_apk': '/app/SameVersion.apk'},
            {'image': 'a33_system', 'base_apk': newer},
        ])
        issues = {row['base_apk']: row['metadata_issues'] for row in result['candidates']}
        self.assertEqual(issues[broken], ['certificate_mismatch'])
        self.assertEqual(issues[missing], ['missing_split_certificate'])
        self.assertEqual(issues['/app/Standalone/split_styles.apk'], ['invalid_or_duplicate_split_names'])
        self.assertNotIn('/app/NoMarker.apk', issues)
        self.assertNotIn('/app/Port.apk', issues)

    def test_does_not_rank_sets_without_a_unique_base_or_matching_versions(self):
        base = {'path': '/app/Camera/base.apk', 'package': 'com.example.camera',
                'version_code': '10', 'signer_cert_sha256': ['1' * 64],
                'leica_archive_entries': ['assets/Leica/portrait.dat']}
        split = {**base, 'path': '/app/Camera/split_styles.apk', 'split_name': 'styles',
                 'leica_candidate_base_apk': base['path']}
        for entries, issue in (
            ([split], 'missing_or_duplicate_base_apk'),
            ([base, base, split], 'missing_or_duplicate_base_apk'),
            ([base, {**split, 'version_code': '11'}], 'package_or_version_mismatch'),
        ):
            with self.subTest(issue=issue, entries=len(entries)):
                summary = summarize_leica_candidates({'a33_product': {'components': {'camera': entries}}})
                self.assertIn(issue, summary['candidates'][0]['metadata_issues'])
                self.assertEqual(summary['highest_version_code_by_package'], {})


class LeicaSplitDependencyTest(unittest.TestCase):
    def test_feature_chain_and_configuration_target(self):
        def split(name, attrs='', dependency=''):
            dump = f'  E: manifest (line=1)\n{attrs}'
            if dependency:
                dump += (f'    E: uses-split (line=2)\n'
                         f'      A: android:name="{dependency}"\n')
            return {'split_name': name, 'camera_manifest_requirements': camera_manifest_requirements(dump)}

        feature = '    A: android:isFeatureSplit=true\n'
        first = split('filters', feature)
        second = split('portrait', feature, 'filters')
        config = split('config.zh', '    A: configForSplit="portrait"\n')
        self.assertEqual(camera_split_requirements([first, second, config]), [])

        first = split('filters', feature, 'portrait')
        self.assertEqual(camera_split_requirements([first, second, config]),
                         ['cyclic_feature_split_dependencies'])

        config = split('config.zh', '    A: configForSplit="config.en"\n')
        self.assertEqual(camera_split_requirements([split('config.en'), config]),
                         ['config_targets_non_feature_split'])


class LeicaLibraryTest(unittest.TestCase):
    def test_reads_versioned_and_native_library_manifest_declarations(self):
        dump = '''  E: manifest (line=1)
    E: application (line=2)
      E: uses-sdk-library (line=3)
        A: android:name="example.camera.sdk"
        A: android:versionMajor=2
        A: android:certDigest="abcd"
      E: uses-native-library (line=4)
        A: android:name="libcamera.so"
        A: android:required=false
'''
        self.assertEqual(camera_manifest_requirements(dump)['library_requirements'], [
            {'tag': 'uses-sdk-library', 'name': 'example.camera.sdk', 'versionMajor': '2', 'certDigest': 'abcd'},
            {'tag': 'uses-native-library', 'name': 'libcamera.so', 'required': 'false'},
        ])

    def test_compares_java_library_declarations_in_selected_target_images(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            target = root / 'r16_system/system/etc/permissions'
            target.mkdir(parents=True)
            (target / 'camera.xml').write_text('''<permissions>
              <library name="example.camera" file="/system/framework/camera.jar"
                       dependency="example.helper:example.odm:example.transitive_missing" />
              <library name="example.helper" file="/system_ext/framework/helper.jar"
                       dependency="example.camera" />
              <library name="example.odm" file="/odm/framework/odm-library.jar" />
              <library name="example.absent" file="/system/framework/absent.jar" />
              <library name="example.apex" file="/apex/com.example/framework/library.jar" />
              <native-library name="example.missing" file="/vendor/lib64/example.so" />
            </permissions>''', encoding='utf-8')
            (target / 'invalid.xml').write_text('<permissions', encoding='utf-8')
            for library in ('r16_system/system/framework/camera.jar', 'r16_system_ext/framework/helper.jar',
                            'r16_odm/framework/odm-library.jar'):
                file = root / library
                file.parent.mkdir(parents=True, exist_ok=True)
                file.touch()
            path = '/app/Camera/Camera.apk'
            images = {'a33_product': {'components': {'camera': [{
                'path': path, 'uses_libraries': [
                    'example.missing', 'example.camera', 'example.absent', 'example.apex',
                ],
            }]}}, 'r16_system': {}, 'r16_system_ext': {}, 'r16_odm': {}}
            summary = {'candidates': [{'image': 'a33_product', 'apk_paths': [path]}]}
            report = leica_library_preflight(images, root, summary)
            self.assertEqual(report['searched_images'], ['r16_odm', 'r16_system', 'r16_system_ext'])
            apk, = report['apks']
            self.assertEqual((apk['image'], apk['path']), ('a33_product', path))
            self.assertEqual(apk['required_java_libraries'], [
                'example.absent', 'example.apex', 'example.camera', 'example.missing',
            ])
            self.assertEqual(apk['without_partition_xml_declaration'], ['example.missing', 'example.transitive_missing'])
            self.assertEqual(apk['declared']['example.camera'], [{
                'image': 'r16_system', 'path': '/system/etc/permissions/camera.xml',
                'file': '/system/framework/camera.jar', 'file_status': 'regular_file',
                'dependencies': ['example.helper', 'example.odm', 'example.transitive_missing'],
            }])
            self.assertEqual(apk['declared']['example.helper'][0]['file_status'], 'regular_file')
            self.assertEqual(apk['declared']['example.odm'][0]['file_status'], 'regular_file')
            self.assertEqual(apk['declared']['example.absent'][0]['file_status'], 'missing')
            self.assertEqual(apk['declared']['example.apex'][0]['file_status'], 'partition_not_scanned')
            self.assertEqual([entry['path'] for entry in report['xml_errors']],
                             ['/system/etc/permissions/invalid.xml'])


    def test_declared_paths_stay_inside_the_mapped_partition(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            mounts = {'r16_system': root}
            for path in ('/system/../outside.jar', '/system//camera.jar', 'system/camera.jar',
                         '/system/C:/camera.jar', '/system/framework\\camera.jar'):
                with self.subTest(path=path):
                    self.assertEqual(r16_library_file_status(path, mounts), 'unsupported_path')
            (root / 'system/framework').mkdir(parents=True)
            self.assertEqual(r16_library_file_status('/system/framework', mounts), 'not_regular')
            try:
                (root / 'system/lib-link').symlink_to(root / 'system/framework', target_is_directory=True)
            except OSError:
                self.skipTest('Creating a symbolic link is unavailable in this test environment')
            self.assertEqual(r16_library_file_status('/system/lib-link/camera.jar', mounts), 'symlink_unresolved')


class LeicaStagingTest(unittest.TestCase):
    def test_stages_verified_apks_and_native_libraries_and_rejects_changed_payload(self):
        with TemporaryDirectory() as directory:
            mount_root = Path(directory)
            image = mount_root / 'a33_product'
            paths = ('/app/Photo/base.apk', '/app/Photo/split_styles.apk', '/app/Photo/lib/arm64/libphoto.so')
            payloads = dict(zip(paths, (b'base', b'split', b'library')))
            for path, content in payloads.items():
                file = image / path[1:]
                file.parent.mkdir(parents=True, exist_ok=True)
                file.write_bytes(content)
            digests = {path: sha256(content).hexdigest() for path, content in payloads.items()}
            package = 'com.example.camera'
            common = {'package': package, 'version_code': '10', 'signer_cert_sha256': ['a' * 64]}
            base_requirements = camera_manifest_requirements('''  E: manifest (line=1)
    A: android:sharedUserId(0x0101000b)="com.example.shareduid"
    A: android:isSplitRequired=true
    A: android:requiredSplitTypes="camera_abi"
    E: uses-split (line=2)
      A: android:name(0x01010003)="styles"
''')
            split_requirements = camera_manifest_requirements('''  E: manifest (line=1)
    A: android:splitTypes="camera_abi"
''')
            base = {**common, 'path': paths[0], 'sha256': digests[paths[0]],
                    'camera_manifest_requirements': base_requirements,
                    'leica_archive_entries': ['assets/Leica/portrait.dat'],
                    'adjacent_native_libs': [{'path': 'lib/arm64/libphoto.so', 'sha256': digests[paths[2]]}]}
            split = {**common, 'path': paths[1], 'sha256': digests[paths[1]],
                     'split_name': 'styles', 'leica_candidate_base_apk': paths[0],
                     'camera_manifest_requirements': split_requirements}
            image_pin = {'image': 'work/base/product.img', 'bytes': 4096, 'sha256': 'b' * 64}
            images = {'a33_product': {**image_pin, 'components': {'camera': [base, split]}}}

            result = BytesIO()
            package_leica_candidate(images, mount_root, package, result)
            with ZipFile(result) as archive:
                self.assertEqual(set(archive.namelist()), {'leica-source.json', *('payload' + p for p in paths)})
                self.assertEqual({p: archive.read('payload' + p) for p in paths}, payloads)
                manifest = json.loads(archive.read('leica-source.json'))
                self.assertEqual(manifest['source_image'], image_pin)
                self.assertEqual(manifest['payload_sha256'], digests)
                self.assertEqual(manifest['apk_requirements'][paths[0]]['camera_manifest_requirements'], {
                    'shared_user_id': 'com.example.shareduid', 'uses_splits': ['styles'],
                    'config_for_split': None, 'is_feature_split': None, 'is_split_required': 'true',
                    'required_split_types': ['camera_abi'], 'split_types': [],
                    'library_requirements': [],
                })

            missing_feature = camera_manifest_requirements('''  E: manifest (line=1)
    A: configForSplit="missing_feature" (Raw: "missing_feature")
    A: android:splitTypes="camera_abi"
''')
            for requirements, error in (
                ({**split_requirements, 'split_types': []}, 'missing_required_split_types'),
                (missing_feature, 'missing_or_invalid_required_split'),
                (None, 'missing_camera_manifest_requirements'),
            ):
                split['camera_manifest_requirements'] = requirements
                with self.assertRaisesRegex(ValueError, error):
                    package_leica_candidate(images, mount_root, package, BytesIO())
            split['camera_manifest_requirements'] = split_requirements

            images['a33_system'] = images['a33_product']
            with self.assertRaisesRegex(ValueError, 'share the highest version'):
                package_leica_candidate(images, mount_root, package, BytesIO())
            images['a33_system'] = {**image_pin, 'components': {'camera': [{
                **split, 'path': '/app/New/split_styles.apk', 'version_code': '11',
                'leica_candidate_base_apk': '/app/New/base.apk',
                'leica_archive_entries': ['assets/Leica/new.dat'],
            }]}}
            with self.assertRaisesRegex(ValueError, 'Unresolved Leica candidate'):
                package_leica_candidate(images, mount_root, package, BytesIO())
            del images['a33_system']

            extra = image / 'app/Photo/extra.apk'
            extra.touch()
            with self.assertRaisesRegex(ValueError, 'Unclassified APK siblings'):
                package_leica_candidate(images, mount_root, package, BytesIO())
            extra.unlink()

            (image / paths[2][1:]).write_bytes(b'changed')
            with self.assertRaisesRegex(ValueError, 'changed since inspection'):
                package_leica_candidate(images, mount_root, package, BytesIO())


class WalletInventoryTest(unittest.TestCase):
    def test_lists_wallet_dependencies_and_keeps_mixed_allowlists_separate(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in ('MITSMClient', 'MIUIXiaomiAccount', 'MIpay', 'RtMiCloudSDK'):
                apk = root / 'app' / name / (name + '.apk')
                apk.parent.mkdir(parents=True)
                with ZipFile(apk, 'w') as archive:
                    archive.writestr('AndroidManifest.xml', '<manifest/>')
            allowlist = root / 'etc/permissions/platform-extra.xml'
            allowlist.parent.mkdir(parents=True)
            allowlist.write_text('''<permissions>
                <privapp-permissions package="com.miui.tsmclient" />
                <privapp-permissions package="com.xiaomi.micloud.sdk" />
                <privapp-permissions package="com.android.nfc" />
                <privapp-permissions package="com.android.se" />
                <privapp-permissions package="org.codeaurora.ims" />
                <privapp-permissions package="com.android.settings" />
            </permissions>''', encoding='utf-8')

            candidates = find_candidates(root, 'a33_product', {})
            self.assertEqual({Path(entry['path']).name for entry in candidates['wallet']}, {
                'MITSMClient.apk', 'MIUIXiaomiAccount.apk', 'MIpay.apk', 'RtMiCloudSDK.apk', 'platform-extra.xml',
            })
            for group, packages in {
                'wallet': ['com.miui.tsmclient', 'com.xiaomi.micloud.sdk'],
                'nfc': ['com.android.nfc', 'com.android.se'],
                'qti_ims': ['org.codeaurora.ims'],
            }.items():
                entry = next(item for item in candidates[group]
                             if item['path'] == '/etc/permissions/platform-extra.xml')
                self.assertEqual(len(entry['permission_allowlist_blocks']), len(packages))
                for block, package in zip(entry['permission_allowlist_blocks'], packages):
                    self.assertIn(f'package="{package}"', block)

    def test_reports_full_manifest_details_for_wallet_and_nfc_candidates(self):
        manifests = {
            'MiPayWallet': ('com.mipay.wallet', '''  E: manifest (line=1)
    E: application (line=2)
      E: uses-library (line=3)
        A: android:name(0x01010003)="example.required"
        A: android:required(0x0101028e)=true
      E: uses-library (line=4)
        A: android:name(0x01010003)="example.optional"
        A: android:required(0x0101028e)=false
'''),
            'MITSMClient': ('com.miui.tsmclient', '''  E: manifest (line=1)
    A: android:sharedUserId(0x0101000b)="android.uid.nfc" (Raw: "android.uid.nfc")
    E: application (line=2)
      E: uses-library (line=3)
        A: android:name(0x01010003)="micloud-sdk"
      E: uses-library (line=4)
        A: android:name(0x01010003)="example.optional"
        A: android:required(0x0101028e)=(type 0x12)0x0
'''),
            'RtMiCloudSDK': ('com.xiaomi.micloud.sdk', '''  E: manifest (line=1)
    E: application (line=2)
      E: library (line=3)
        A: http://schemas.android.com/apk/res/android:name(0x01010003)="micloud-sdk" (Raw: "micloud-sdk")
'''),
            'NfcNci': ('com.android.nfc', '''  E: manifest (line=1)
    A: android:sharedUserId(0x0101000b)="android.uid.nfc"
    E: application (line=2)
'''),
        }

        def run(command, **_kwargs):
            tool, dump, mode, filename, *options = command
            self.assertEqual((tool, dump), ('aapt2', 'dump'))
            package, xmltree = manifests[Path(filename).stem]
            if mode == 'badging':
                self.assertEqual(options, [])
                return CompletedProcess(command, 0, f"package: name='{package}' versionCode='1'\n")
            self.assertEqual((mode, options), ('xmltree', ['--file', 'AndroidManifest.xml']))
            return CompletedProcess(command, 0, xmltree)

        with TemporaryDirectory() as directory:
            root = Path(directory)
            for name in manifests:
                apk = root / 'priv-app' / name / (name + '.apk')
                apk.parent.mkdir(parents=True)
                with ZipFile(apk, 'w') as archive:
                    archive.writestr('AndroidManifest.xml', '<manifest/>')
            with patch('inspect_dsu_inputs.subprocess.run', side_effect=run):
                candidates = find_candidates(root, 'a33_system_ext', {'aapt2': 'aapt2'})

        for group, expected in {
            'wallet': {
                'com.mipay.wallet': (None, ['example.required'], []),
                'com.miui.tsmclient': ('android.uid.nfc', ['micloud-sdk'], []),
                'com.xiaomi.micloud.sdk': (None, [], ['micloud-sdk']),
            },
            'nfc': {'com.android.nfc': ('android.uid.nfc', [], [])},
        }.items():
            with self.subTest(group=group):
                self.assertEqual({entry['package']: entry['wallet_nfc_manifest'] for entry in candidates[group]}, {
                    package: {'shared_user_id': uid, 'required_uses_libraries': required,
                              'provided_libraries': provided}
                    for package, (uid, required, provided) in expected.items()
                })


class ImsComparisonTest(unittest.TestCase):
    def test_compares_unique_pairs_without_guessing_missing_or_duplicate_splits(self):
        base = {'package': IMS_PACKAGE, 'path': '/priv-app/ims/ims.apk', 'sha256': 'base',
                'requested_permissions': ['android.permission.MODIFY_PHONE_STATE'],
                'signer_cert_sha256': ['base-cert']}
        port = {**base, 'sha256': 'port'}
        port.pop('signer_cert_sha256')
        split = {**base, 'split_name': 'config.arm64_v8a', 'path': '/priv-app/ims/split_arm64.apk'}
        images = {
            'a33_system_ext': {'components': {'qti_ims': [base, split]}},
            'r16_system_ext': {'components': {'qti_ims': [port]}},
        }
        root, extra = compare_ims_packages(images)
        self.assertEqual(root['changed_fields'], ['sha256'])
        self.assertIn('signer_cert_sha256', root['unavailable_fields'])
        self.assertEqual(extra['r16'], [])
        self.assertNotIn('changed_fields', extra)

        images['r16_product'] = {'components': {'qti_ims': [port]}}
        root, _ = compare_ims_packages(images)
        self.assertEqual(len(root['r16']), 2)
        self.assertNotIn('changed_fields', root)


class ImsManifestTest(unittest.TestCase):
    def test_records_service_actions_and_features_with_their_own_attributes(self):
        dump = '''N: android=http://schemas.android.com/apk/res/android (line=1)
  E: manifest (line=1)
    E: application (line=2)
      E: service (line=3)
        A: android:name(0x01010003)=".ModernService" (Raw: ".ModernService")
        A: android:exported(0x01010010)=true
        A: android:permission(0x01010006)="android.permission.BIND_IMS_SERVICE"
        E: meta-data (line=4)
          A: android:name(0x01010003)="android.telephony.ims.MMTEL_FEATURE"
          A: android:value(0x01010024)=true
        E: intent-filter (line=5)
          E: action (line=6)
            A: android:name(0x01010003)="android.telephony.ims.ImsService"
          E: action (line=7)
            A: android:name(0x01010003)="android.intent.action.VIEW"
      E: service (line=8)
        A: http://schemas.android.com/apk/res/android:name(0x01010003)=".CompatService"
        A: android:enabled(0x0101000e)=@0x7f050001
        E: intent-filter (line=9)
          E: action (line=10)
            A: android:name(0x01010003)="android.telephony.ims.compat.ImsService"
      E: service (line=11)
        A: android:name(0x01010003)=".OtherService"
        E: intent-filter (line=12)
          E: action (line=13)
            A: android:name(0x01010003)="android.intent.action.VIEW"
'''
        self.assertEqual(ims_service_declarations(dump), [{
            'name': '.ModernService',
            'exported': 'true',
            'permission': 'android.permission.BIND_IMS_SERVICE',
            'actions': ['android.telephony.ims.ImsService'],
            'feature_metadata': {'android.telephony.ims.MMTEL_FEATURE': 'true'},
        }, {
            'name': '.CompatService',
            'enabled': '@0x7f050001',
            'actions': ['android.telephony.ims.compat.ImsService'],
            'feature_metadata': {},
        }])

    def test_rejects_output_without_manifest(self):
        with self.assertRaisesRegex(ValueError, 'No manifest element'):
            ims_service_declarations('aapt2 error')


class DolbyInventoryTest(unittest.TestCase):
    def test_sku_config_retains_both_dap_regs_and_marks_missing_library(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            effects = root / 'etc/audio/sku_ukee/audio_effects.xml'
            effects.parent.mkdir(parents=True)
            effects.write_text(EFFECTS, encoding='utf-8')
            for path in ('lib/soundfx/libswdap.so', 'lib64/soundfx/libswdap.so', 'lib64/soundfx/libhwdap.so'):
                library = root / path
                library.parent.mkdir(parents=True, exist_ok=True)
                library.touch()
            entries = find_candidates(root, 'a33_vendor', {})['dolby']
            config = next(item['audio_effect_config'] for item in entries
                          if item['path'] == '/etc/audio/sku_ukee/audio_effects.xml')
            self.assertTrue(config['has_xinclude'])
            self.assertEqual(config['include_issues'], [
                {'href': 'audio_effects_base.xml', 'status': 'unreadable_include'},
            ])
            self.assertEqual(config['shared_uuids'], {
                '9d4921da-8225-4f29-aefa-39537a04bcaa': ['dap_mod', 'dap'],
            })
            registrations = {item['effect']: item for item in config['registrations']}
            self.assertEqual(set(registrations), {'dap_mod', 'dap', 'vqe'})
            self.assertEqual(registrations['dap_mod']['same_image_filename_matches'], [
                '/lib/soundfx/libswdap.so', '/lib64/soundfx/libswdap.so',
            ])
            self.assertEqual(registrations['dap']['same_image_filename_matches'], [
                '/lib64/soundfx/libhwdap.so',
            ])
            self.assertEqual(registrations['vqe']['same_image_filename_matches'], [])
            self.assertEqual(registrations['dap']['absolute_library_paths'], {
                '/vendor/lib64/soundfx/libhwdap.so': {
                    'file_status': 'regular_file', 'abi': 'invalid_elf_header',
                    'sha256': sha256(b'').hexdigest(),
                },
            })

    def test_checks_exact_cross_partition_path_separately_from_same_name(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            vendor = root / 'vendor'
            odm = root / 'odm'
            config = vendor / 'etc/audio_effects.xml'
            config.parent.mkdir(parents=True)
            config.write_text(EFFECTS.replace('/vendor/lib64/', '/odm/lib64/'), encoding='utf-8')
            decoy = vendor / 'lib64/soundfx/libhwdap.so'
            decoy.parent.mkdir(parents=True)
            decoy.touch()
            actual = odm / 'lib64/soundfx/libhwdap.so'
            actual.parent.mkdir(parents=True)
            partitions = {'vendor': vendor, 'odm': odm}

            def scan():
                return find_candidates(vendor, 'r16_vendor', {}, partitions=partitions)['dolby']

            def dap_effect(entries):
                effects = next(entry['audio_effect_config'] for entry in entries
                               if entry['path'] == '/etc/audio_effects.xml')
                return next(effect for effect in effects['registrations'] if effect['effect'] == 'dap')

            effect = dap_effect(scan())
            self.assertEqual(effect['same_image_filename_matches'], ['/lib64/soundfx/libhwdap.so'])
            absolute = '/odm/lib64/soundfx/libhwdap.so'
            self.assertEqual(effect['absolute_library_paths'][absolute], {'file_status': 'missing'})
            header = bytearray(64)
            header[:7] = b'\x7fELF\x02\x01\x01'
            header[16:20] = b'\x03\x00\xb7\x00'
            actual.write_bytes(header)
            before = scan()
            self.assertEqual(dap_effect(before)['absolute_library_paths'][absolute], {
                'file_status': 'regular_file', 'abi': 'arm64', 'sha256': sha256(header).hexdigest(),
            })
            header[-1] = 1
            actual.write_bytes(header)
            self.assertEqual(compare_vendor_dolby(before, scan()), {
                'added': [], 'removed': [], 'changed': ['/etc/audio_effects.xml'], 'unchanged_count': 1,
            })
            del partitions['odm']
            self.assertEqual(dap_effect(scan())['absolute_library_paths'][absolute],
                             {'file_status': 'partition_not_scanned'})

    def test_resolves_system_vendor_alias_only_when_declared_in_the_image(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            system = root / 'system_image'
            vendor = root / 'vendor_image'
            alias = system / 'system/vendor'
            alias.parent.mkdir(parents=True)
            library = vendor / 'lib64/soundfx/libhwdap.so'
            library.parent.mkdir(parents=True)
            library.touch()
            android_path = '/system/vendor/lib64/soundfx/libhwdap.so'
            mounts = {'r16_system': system, 'r16_vendor': vendor}
            self.assertEqual(r16_library_file_status(android_path, mounts), 'missing')
            try:
                alias.symlink_to('../vendor', target_is_directory=True)
            except OSError:
                self.skipTest('Creating a symbolic link is unavailable in this test environment')
            self.assertEqual(r16_library_file_status(android_path, mounts), 'regular_file')
            self.assertEqual(r16_library_file_status(android_path, {'r16_system': system}),
                             'partition_not_scanned')
            alias.unlink()
            alias.symlink_to('/odm', target_is_directory=True)
            self.assertEqual(r16_library_file_status(android_path, mounts), 'symlink_unresolved')

    def test_expands_local_audio_fragments_and_reports_unresolved_includes(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / 'etc/audio_effects.xml'
            fragments = config.parent / 'fragments'
            fragments.mkdir(parents=True)
            config.write_text('''<audio_effects_conf xmlns:xi="http://www.w3.org/2001/XInclude">
                <libraries><xi:include href="fragments/software.xml" /></libraries>
                <effects><effect name="surround" library="dap_mod" /></effects>
                <xi:include href="fragments/routes.xml" />
                <xi:include href="audio_effects.xml" />
                <xi:include href="../outside.xml" />
            </audio_effects_conf>''', encoding='utf-8')
            (fragments / 'software.xml').write_text(
                '<library name="dap_mod" path="libswdap.so" />', encoding='utf-8')
            (fragments / 'routes.xml').write_text('''<postprocess xmlns:xi="http://www.w3.org/2001/XInclude">
                <xi:include href="stream.xml" />
            </postprocess>''', encoding='utf-8')
            (fragments / 'stream.xml').write_text(
                '<stream type="music"><apply effect="surround" /></stream>', encoding='utf-8')
            entries = find_candidates(root, 'r16_vendor', {})['dolby']
            effects = next(entry['audio_effect_config'] for entry in entries
                           if entry['path'] == '/etc/audio_effects.xml')
            self.assertTrue(effects['has_xinclude'])
            effect, = effects['registrations']
            self.assertEqual(effect['declared_paths'], ['libswdap.so'])
            self.assertEqual(effect['configured_routes'], [
                {'section': 'postprocess', 'tag': 'stream', 'attributes': {'type': 'music'}},
            ])
            self.assertCountEqual(effects['include_issues'], [
                {'href': 'audio_effects.xml', 'status': 'include_cycle_or_depth_limit'},
                {'href': '../outside.xml', 'status': 'unsupported_include'},
            ])
            self.assertEqual(effects['include_sha256'], {
                f'fragments/{name}': sha256((fragments / name).read_bytes()).hexdigest()
                for name in ('software.xml', 'routes.xml', 'stream.xml')
            })
            (fragments / 'stream.xml').write_text(
                '<stream type="ring"><apply effect="surround" /></stream>', encoding='utf-8')
            updated_entries = find_candidates(root, 'r16_vendor', {})['dolby']
            comparison = compare_vendor_dolby(entries, updated_entries)
            self.assertEqual(comparison['changed'], ['/etc/audio_effects.xml'])
            self.assertEqual(comparison['added'], [])
            self.assertEqual(comparison['removed'], [])

            # Changed fragment bytes must still be reported when the new XML is invalid.
            invalid_fragment = b'<stream type="ring">'
            (fragments / 'stream.xml').write_bytes(invalid_fragment)
            invalid_entries = find_candidates(root, 'r16_vendor', {})['dolby']
            invalid_config = next(entry['audio_effect_config'] for entry in invalid_entries
                                  if entry['path'] == '/etc/audio_effects.xml')
            self.assertIn({'href': 'stream.xml', 'status': 'invalid_include_xml'},
                          invalid_config['include_issues'])
            self.assertEqual(invalid_config['include_sha256']['fragments/stream.xml'],
                             sha256(invalid_fragment).hexdigest())
            self.assertEqual(compare_vendor_dolby(updated_entries, invalid_entries)['changed'],
                             ['/etc/audio_effects.xml'])

    def test_reports_proxy_backends_and_configured_routes(self):
        xml = '''<audio_effects_conf xmlns="http://schemas.android.com/audio/audio_effects_conf/v2_0">
            <libraries>
                <library name="effect_proxy" path="libeffectproxy.so" />
                <library name="dap_mod" path="libswdap.so" />
                <library name="dap" path="libhwdap.so" />
            </libraries>
            <effects>
                <effectProxy name="surround" library="effect_proxy" uuid="11111111-2222-3333-4444-555555555555">
                    <libsw library="dap_mod" uuid="AAAAAAAA-BBBB-CCCC-DDDD-EEEEEEEEEEEE" />
                    <libhw library="dap" />
                </effectProxy>
            </effects>
            <postprocess>
                <stream type="music"><apply effect="surround" /></stream>
                <stream type="alarm"><apply effect="other_effect" /></stream>
            </postprocess>
            <deviceEffects>
                <devicePort type="AUDIO_DEVICE_OUT_SPEAKER" address=""><apply effect="surround" /></devicePort>
            </deviceEffects>
        </audio_effects_conf>'''
        with TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / 'etc/audio_effects.xml'
            config.parent.mkdir()
            config.write_text(xml, encoding='utf-8')
            soundfx = root / 'lib64/soundfx'
            soundfx.mkdir(parents=True)
            (soundfx / 'libswdap.so').touch()
            entries = find_candidates(root, 'r16_vendor', {})['dolby']
            effects = next(entry['audio_effect_config'] for entry in entries if entry['path'] == '/etc/audio_effects.xml')
            effect, = effects['registrations']
            self.assertEqual(effect['effect'], 'surround')
            self.assertEqual(effect['configured_routes'], [
                {'section': 'postprocess', 'tag': 'stream', 'attributes': {'type': 'music'}},
                {'section': 'deviceEffects', 'tag': 'devicePort',
                 'attributes': {'type': 'AUDIO_DEVICE_OUT_SPEAKER', 'address': ''}},
            ])
            sw, hw = effect['proxy_libraries']
            self.assertEqual(sw['uuid'], 'aaaaaaaa-bbbb-cccc-dddd-eeeeeeeeeeee')
            self.assertEqual(sw['same_image_library_abi'], {'/lib64/soundfx/libswdap.so': 'invalid_elf_header'})
            self.assertEqual(hw['declared_paths'], ['libhwdap.so'])
            self.assertEqual(hw['same_image_filename_matches'], [])

    def test_scans_legacy_conf_and_reports_unclosed_blocks(self):
        conf = '''
# A comment with braces { } is ignored.
libraries {
  proxy {
    path /vendor/lib/soundfx/libeffectproxy.so
  }
  dap_mod {
    path /vendor/lib/soundfx/libswdap.so # software implementation
  }
}
effects {
  surround {
    library proxy
    uuid 11111111-2222-3333-4444-555555555555
    libsw {
      library dap_mod
      uuid 9d4921da-8225-4f29-aefa-39537a04bcaa
    }
  }
}
output_session_processing {
  music {
    surround { }
  }
}
'''
        with TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / 'etc/audio/sku_ukee/audio_effects.conf'
            config.parent.mkdir(parents=True)
            config.write_text(conf, encoding='utf-8-sig')
            bad_config = config.with_name('audio_effects_broken.conf')
            bad_config.write_text('libraries {\n', encoding='utf-8')
            entries = {entry['path']: entry for entry in find_candidates(root, 'r16_vendor', {})['dolby']}
            parsed = entries['/etc/audio/sku_ukee/audio_effects.conf']['audio_effect_config']
            effect, = parsed['registrations']
            self.assertEqual(effect['configured_routes'], [
                {'section': 'postprocess', 'tag': 'stream', 'attributes': {'type': 'music'}},
            ])
            backend, = effect['proxy_libraries']
            self.assertEqual(backend['absolute_library_paths'], {
                '/vendor/lib/soundfx/libswdap.so': {'file_status': 'missing'},
            })
            self.assertEqual(entries['/etc/audio/sku_ukee/audio_effects_broken.conf']['audio_effect_config_error'],
                             'Unclosed block in effects configuration')

    def test_detects_mislabeled_dolby_libraries_with_the_same_filename(self):
        def elf_header(elf_class, machine):
            header = bytearray(52 if elf_class == 1 else 64)
            header[:7] = b'\x7fELF' + bytes((elf_class, 1, 1))
            header[16:20] = b'\x03\x00' + machine.to_bytes(2, 'little')
            return header

        with TemporaryDirectory() as directory:
            root = Path(directory)
            config = root / 'etc/audio_effects.xml'
            config.parent.mkdir()
            config.write_text(EFFECTS, encoding='utf-8')
            for relative, content in (
                ('lib/soundfx/libswdap.so', elf_header(1, 40)),
                ('lib64/soundfx/libswdap.so', elf_header(1, 40)),
                ('lib64/soundfx/libhwdap.so', elf_header(2, 183)),
                ('lib64/soundfx/libswvqe.so', elf_header(2, 183)[:52]),
            ):
                library = root / relative
                library.parent.mkdir(parents=True, exist_ok=True)
                library.write_bytes(content)
            entries = find_candidates(root, 'r16_vendor', {})['dolby']
            effects = next(entry['audio_effect_config'] for entry in entries
                           if entry['path'] == '/etc/audio_effects.xml')
            abis = {entry['effect']: entry['same_image_library_abi'] for entry in effects['registrations']}
            self.assertEqual(abis['dap_mod'], {
                '/lib/soundfx/libswdap.so': 'arm',
                '/lib64/soundfx/libswdap.so': 'abi_directory_mismatch',
            })
            self.assertEqual(abis['dap'], {'/lib64/soundfx/libhwdap.so': 'arm64'})
            self.assertEqual(abis['vqe'], {})
            # Declare the VQE library and verify that a truncated ELF counts as invalid.
            config.write_text(EFFECTS.replace('<libraries>',
                              '<libraries><library name="vqe" path="libswvqe.so" />'), encoding='utf-8')
            entries = find_candidates(root, 'r16_vendor', {})['dolby']
            effects = next(entry['audio_effect_config'] for entry in entries
                           if entry['path'] == '/etc/audio_effects.xml')
            vqe = next(entry for entry in effects['registrations'] if entry['effect'] == 'vqe')
            self.assertEqual(vqe['same_image_library_abi'], {
                '/lib64/soundfx/libswvqe.so': 'invalid_elf_header',
            })

    def test_audio_effect_apk_is_listed_as_a_candidate(self):
        with TemporaryDirectory() as directory:
            root = Path(directory)
            apk = root / 'system/app/AudioEffect/AudioEffect.apk'
            apk.parent.mkdir(parents=True)
            with ZipFile(apk, 'w') as archive:
                archive.writestr('AndroidManifest.xml', '<manifest/>')
                archive.writestr('lib/arm64-v8a/libembedded.so', b'embedded')
            sidecar = apk.parent / 'lib/arm64/libnative-vafx.so'
            sidecar.parent.mkdir(parents=True)
            sidecar.write_bytes(b'vafx')
            entries = find_candidates(root, 'a33_system', {})['dolby']
            self.assertEqual([entry['path'] for entry in entries], ['/system/app/AudioEffect/AudioEffect.apk'])
            self.assertEqual(entries[0]['embedded_native_libs'], ['lib/arm64-v8a/libembedded.so'])
            self.assertEqual(entries[0]['adjacent_native_libs'], [{
                'path': 'lib/arm64/libnative-vafx.so', 'sha256': sha256(b'vafx').hexdigest(),
            }])

    def test_r16_vendor_scan_detects_equal_size_dolby_changes(self):
        with TemporaryDirectory() as directory:
            base = Path(directory) / 'base'
            port = Path(directory) / 'port'
            for root, payload in ((base, b'32'), (port, b'64')):
                libraries = root / 'lib64/soundfx'
                libraries.mkdir(parents=True)
                (libraries / 'libhwdap.so').write_bytes(payload)
                (libraries / 'libswdap.so').write_bytes(b'same')
            (base / 'lib64/soundfx/libswvqe.so').touch()
            (port / 'lib64/soundfx/libswgamedap.so').touch()
            base_entries = find_candidates(base, 'a33_vendor', {})['dolby']
            port_entries = find_candidates(port, 'r16_vendor', {})['dolby']
            self.assertEqual(compare_vendor_dolby(base_entries, port_entries), {
                'added': ['/lib64/soundfx/libswgamedap.so'],
                'removed': ['/lib64/soundfx/libswvqe.so'],
                'changed': ['/lib64/soundfx/libhwdap.so'],
                'unchanged_count': 1,
            })

    def test_r16_vendor_pin_uses_packaged_image_digest(self):
        pins = {label: (path, size, digest) for label, path, size, digest in image_pins()}
        vendor = load_json(R16_REPORT)['entries']['vendor.img']
        self.assertEqual(pins['r16_vendor'], ('work/dsu/r16/vendor.img', vendor['bytes'], vendor['sha256']))
        self.assertNotEqual(pins['a33_vendor'][2], pins['r16_vendor'][2])


if __name__ == '__main__':
    unittest.main()
