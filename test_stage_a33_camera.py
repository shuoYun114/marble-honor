"""Regression checks for the pinned offline r18 camera product stage."""

from copy import copy
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET

import stage_a33_camera as stage


GRANTED = 'android.permission.WRITE_MEDIA_STORAGE'
OTHER_PRIVILEGED = 'android.permission.SYSTEM_CAMERA'
NOT_PRIVILEGED = 'android.permission.NOT_PRIVILEGED'
MISSING = 'mediatek.permission.ACCESS_APU_SYS'
CAMERA_BYTES = b'original APK bytes including the signature'
DONOR_XML = f'''<permissions>
  <privapp-permissions package="com.android.camera">
    <permission name="{GRANTED}" />
    <permission name="{NOT_PRIVILEGED}" />
    <permission name="{MISSING}" />
  </privapp-permissions>
  <privapp-permissions package="com.miui.gallery">
    <permission name="{OTHER_PRIVILEGED}" />
  </privapp-permissions>
  <hidden-api-whitelisted-app package="com.android.camera" />
</permissions>'''
FRAMEWORK_DUMP = f'''N: android=http://schemas.android.com/apk/res/android (line=1)
  E: manifest (line=1)
    A: package="android" (Raw: "android")
      E: permission (line=2)
        A: http://schemas.android.com/apk/res/android:name(0x01010003)="{GRANTED}"
        A: http://schemas.android.com/apk/res/android:protectionLevel(0x01010009)=0x04000132
      E: permission (line=3)
        A: android:name(0x01010003)="{NOT_PRIVILEGED}"
        A: android:protectionLevel(0x01010009)=0x00000002
      E: permission (line=4)
        A: android:name(0x01010003)="{OTHER_PRIVILEGED}"
        A: android:protectionLevel(0x01010009)=0x00000012
      E: uses-permission (line=5)
        A: android:name(0x01010003)="{MISSING}"
        A: android:protectionLevel(0x01010009)=0x00000012
'''


class CameraAllowlistTest(unittest.TestCase):
    def test_intersects_only_camera_donor_grants_with_privileged_declarations(self):
        content, included, excluded = stage.camera_allowlist(DONOR_XML, FRAMEWORK_DUMP)
        self.assertEqual(included, [GRANTED])
        self.assertEqual(excluded, [NOT_PRIVILEGED, MISSING])
        root = ET.fromstring(content)
        self.assertEqual(root.tag, 'permissions')
        block, = root
        self.assertEqual(block.tag, 'privapp-permissions')
        self.assertEqual(block.attrib, {'package': 'com.android.camera'})
        grant, = block
        self.assertEqual(grant.tag, 'permission')
        self.assertEqual(grant.attrib, {'name': GRANTED})

    def test_rejects_ambiguous_donor_or_framework_metadata(self):
        inputs = (
            (DONOR_XML.replace('com.miui.gallery', 'com.android.camera'), FRAMEWORK_DUMP, 'one donor allowlist'),
            (DONOR_XML.replace(NOT_PRIVILEGED, GRANTED), FRAMEWORK_DUMP, 'duplicate donor'),
            ('<!DOCTYPE permissions [<!ENTITY test "test">]>' + DONOR_XML, FRAMEWORK_DUMP, 'DOCTYPE'),
            (DONOR_XML, FRAMEWORK_DUMP.replace(OTHER_PRIVILEGED, GRANTED), 'duplicate framework'),
            (DONOR_XML, FRAMEWORK_DUMP.replace('0x04000132', '-1'), 'protectionLevel'),
            (DONOR_XML, FRAMEWORK_DUMP.replace('0x04000132', '0x2'), 'No privileged donor permissions'),
        )
        for donor, framework, error in inputs:
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, error):
                stage.camera_allowlist(donor, framework)


class CameraProductTest(unittest.TestCase):
    def setUp(self):
        work = Path(self.enterContext(TemporaryDirectory()))
        self.source = work / 'r17/product.tar'
        self.source.parent.mkdir()
        self.apk = self.source.with_name('a33-MiuiCamera.apk')
        self.apk.write_bytes(CAMERA_BYTES)
        self.donor = work / 'a33-camera-permissions.xml'
        self.donor.write_text(DONOR_XML, encoding='utf-8')
        self.framework = work / 'r16-framework-manifest.txt'
        self.framework.write_text(FRAMEWORK_DUMP, encoding='utf-8')
        self.output = work / 'r18/camera-product.tar'
        self.output.parent.mkdir()
        self.old_output = b'previous publication'
        self.output.write_bytes(self.old_output)
        self.make_source_tar()

    def make_source_tar(self, extra=None):
        with tarfile.open(self.source, 'w:', format=tarfile.PAX_FORMAT) as archive:
            for path in ('.', './priv-app', './etc', './etc/permissions'):
                member = tarfile.TarInfo(path)
                member.type = tarfile.DIRTYPE
                member.mode = 0o755
                archive.addfile(member)
            payload = b'untouched file contents'
            member = tarfile.TarInfo('./etc/existing')
            member.size = len(payload)
            member.pax_headers = {'atime': '42.28', 'SCHILY.xattr.user.test': 'keep me',
                                  'SCHILY.xattr.security.selinux': 'u:object_r:existing_file:s0'}
            archive.addfile(member, BytesIO(payload))
            if extra:
                archive.addfile(tarfile.TarInfo(extra))

    def builder(self):
        return patch.multiple(stage, PRODUCT_SOURCE=self.source, CAMERA_SOURCE=self.apk,
                              ALLOWLIST_SOURCE=self.donor, FRAMEWORK_SOURCE=self.framework, OUTPUT=self.output,
                              PRODUCT_SHA256=sha256(self.source.read_bytes()).hexdigest(),
                              CAMERA_SHA256=sha256(self.apk.read_bytes()).hexdigest(),
                              ALLOWLIST_SHA256=sha256(self.donor.read_bytes()).hexdigest(),
                              FRAMEWORK_SHA256=sha256(self.framework.read_bytes()).hexdigest())

    def assert_previous_output(self):
        self.assertEqual(self.output.read_bytes(), self.old_output)
        self.assertEqual(list(self.output.parent.iterdir()), [self.output])

    def test_appends_only_the_camera_and_allowlist_without_rewriting_base_records(self):
        base_bytes = self.source.read_bytes()
        with self.builder():
            report = stage.stage_camera_product()
            self.assertEqual(stage.stage_camera_product(), report)
        self.assertEqual(self.source.read_bytes(), base_bytes)
        self.assertEqual(self.apk.read_bytes(), CAMERA_BYTES)
        self.assertEqual(report['camera_sha256'], sha256(CAMERA_BYTES).hexdigest())
        result = self.output.read_bytes()
        self.assertEqual(report['sha256'], sha256(result).hexdigest())
        self.assertEqual(report['permissions'], [GRANTED])
        with tarfile.open(self.source, 'r:') as before, tarfile.open(self.output, 'r:') as after:
            source_paths = before.getnames()
            end = before.offset
            self.assertEqual(result[:end], base_bytes[:end])
            self.assertEqual(after.getnames(), [*source_paths, './priv-app/MiuiCamera',
                                                './priv-app/MiuiCamera/MiuiCamera.apk',
                                                './etc/permissions/privapp-permissions-miuicamera.xml'])
            for path, mode in zip(stage.ADDED_PATHS, (0o755, 0o644, 0o644)):
                member = after.getmember(f'./{path}')
                self.assertEqual((member.mode, member.uid, member.gid), (mode, 0, 0))
                self.assertEqual(member.pax_headers, {
                    'RHT.security.selinux': 'u:object_r:system_file:s0',
                    'SCHILY.xattr.security.selinux': 'u:object_r:system_file:s0',
                })
            self.assertTrue(after.getmember(f'./{stage.CAMERA_DIR}').isdir())
            with after.extractfile(f'./{stage.CAMERA_APK}') as stream:
                self.assertEqual(stream.read(), CAMERA_BYTES)
            with after.extractfile(f'./{stage.ALLOWLIST_PATH}') as stream:
                self.assertEqual(stream.read(), stage.camera_allowlist(DONOR_XML, FRAMEWORK_DUMP)[0])

    def test_rejects_duplicates_and_camera_path_collisions(self):
        for extra, error in (
            ('etc/existing', 'Duplicate TAR path'),
            ('./etc/existing', 'Duplicate TAR path'),
            ('./etc/../etc/existing', 'Unexpected TAR path'),
            (stage.ALLOWLIST_PATH, 'already contains a camera path'),
            (stage.CAMERA_APK, 'already contains a camera path'),
            (f'{stage.CAMERA_DIR}/unexpected-file', 'already contains a camera path'),
        ):
            with self.subTest(extra=extra):
                self.make_source_tar(extra)
                with self.builder(), self.assertRaisesRegex(ValueError, error):
                    stage.stage_camera_product()
                self.assert_previous_output()

    def test_rejects_modified_bytes_of_any_pinned_source(self):
        for path in (self.source, self.apk, self.donor, self.framework):
            with self.subTest(path=path.name):
                original = path.read_bytes()
                with self.builder():
                    path.write_bytes(original + b'\n')
                    try:
                        with self.assertRaisesRegex(ValueError, 'SHA-256'):
                            stage.stage_camera_product()
                    finally:
                        path.write_bytes(original)
                self.assert_previous_output()

    def test_readback_failure_does_not_publish_candidate(self):
        original_addfile = tarfile.TarFile.addfile

        def alter_label(archive, member, fileobj=None):
            if member.name == f'./{stage.CAMERA_APK}':
                member = copy(member)
                member.pax_headers = {}
            return original_addfile(archive, member, fileobj)

        with self.builder(), patch.object(tarfile.TarFile, 'addfile', alter_label):
            with self.assertRaisesRegex(ValueError, 'Unexpected candidate TAR metadata'):
                stage.stage_camera_product()
        self.assert_previous_output()


if __name__ == '__main__':
    unittest.main()
