"""在内存设备桩上验证回调归属及失败关闭，不使用手机、真实授权数据或人脸。"""
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase

import marble_face as face


class FaceTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.root = Path(tmp.name)
        face.compile_java(cls.root)
        subprocess.run(['javac', '--release', '11', '-cp', cls.root, '-d', cls.root,
                        face.HERE / 'FaceBehavior.java'], check=True)

    def replay(self, *cases):
        for case in cases:
            with self.subTest(case=case):
                subprocess.run(['java', '-ea', '-cp', self.root, face.PACKAGE.replace('/', '.') + '.FaceBehavior',
                                case], check=True, timeout=10)

    def test_scope_and_lockout(self): self.replay('scope', 'policy')
    def test_enrollment_and_challenge(self): self.replay('challenge', 'enroll', 'cancelEnroll')
    def test_owner_removal(self): self.replay('remove')
    def test_authentication(self): self.replay('auth', 'stale', 'mismatch')

    def test_dex_contains_no_stubs(self):
        with TemporaryDirectory() as tmp:
            dex = Path(tmp) / 'classes.dex'
            dex.write_bytes(face.compile_dex())
            lines = subprocess.check_output(['dexdump', dex], text=True).splitlines()
            classes = [l.split("'")[1] for l in lines if l.strip().startswith('Class descriptor')]
            self.assertGreater(len(classes), 4)
            self.assertTrue(all(c.startswith('L' + face.PACKAGE + '/MarbleFace') for c in classes))
