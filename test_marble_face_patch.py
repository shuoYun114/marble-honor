"""独立从 dexdump 核对入口、原指令及访问策略。"""
from io import BytesIO
import marble_face
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import marble_face_patch as face

IMAGE = face.ROOT / 'linux-dsu/r59-connect/system.img'
PACKAGE = 'Lhihonor/android/security/facerecognition/'
MANAGER = PACKAGE + 'FaceRecognizeManagerImpl;'
HELPER = PACKAGE + 'MarbleFace;'
NESTED = PACKAGE + 'MarbleFace$Listener;'
CALLBACK = MANAGER[:-1] + '$FaceRecognizeCallback;'
INFO = MANAGER[:-1] + '$FaceInfo;'
FIELD = MANAGER + '.mMarbleFace:' + HELPER
ARGS = '(Landroid/content/Context;' + CALLBACK + ')'
SETTER = 'setCallback(' + CALLBACK + ')V'
DISPATCH = ('init()I', 'release()I', 'preEnroll()J', 'postEnroll()V',
            'enroll(II[BLandroid/view/Surface;)I', 'cancelEnroll(I)I',
            'getEnrolledFaceIDs()[I', 'getEnrolledFaceIDs(I)[I',
            'getFaceInfo(I)' + INFO, 'getFaceInfo(II)' + INFO, 'remove(II)I', 'remove(III)I',
            'authenticate(JILandroid/view/Surface;)I', 'cancelAuthenticate(J)I', 'getLockoutMode()I')


def mock_dex(nested=NESTED, setter=SETTER):
    with TemporaryDirectory() as tmp:
        src, inner, dex = (Path(tmp) / s for s in ('outer.smali', 'inner.smali', 'mock.dex'))
        code = f'.class final {HELPER}\n.super Ljava/lang/Object;\n'
        for method in ('static create' + ARGS + HELPER, setter, *DISPATCH):
            code += f'.method {method}\n.locals 1\nconst/4 v0, 0x0\nthrow v0\n.end method\n'
        src.write_text(code)
        inner.write_text(f'.class final {nested}\n.super Ljava/lang/Object;\n.field private id:I\n')
        subprocess.run(['java', '-XX:-UsePerfData', f'-Djava.io.tmpdir={tmp}', '-cp', face.JADX,
                        'com.android.tools.smali.smali.Main', 'assemble', src, inner, '-o', dex], check=True)
        return dex.read_bytes()


def dump(data):
    classes, members, methods = {}, {}, {}
    with TemporaryDirectory() as tmp:
        dex = Path(tmp) / 'classes2.dex'
        dex.write_bytes(data)
        with subprocess.Popen(['dexdump', '-d', dex], stdout=subprocess.PIPE) as proc:
            owner = None
            for line in proc.stdout:
                if line.startswith(b'  Class descriptor'):
                    owner = line.split(b"'")[1].decode()
                elif line.startswith(b'  Access flags'):
                    classes[owner] = int(line.split()[3], 16)
                elif line.startswith(b'      name '):
                    name = line.split(b"'")[1].decode()
                elif line.startswith(b'      type '):
                    typ = line.split(b"'")[1].decode()
                    key = (owner, name, typ)
                elif line.startswith(b'      access '):
                    assert key not in members
                    members[key] = (int(line.split()[2], 16), 0)
                elif line.startswith(b'      hiddenapi '):
                    members[key] = (members[key][0], int(line.split()[2], 16))
                elif owner == MANAGER:
                    if line.startswith(b'      registers '):
                        registers = int(line.split()[-1])
                    elif line.startswith(b'      ins '):
                        inputs = int(line.split()[-1])
                        body = []
                        methods[name + typ] = registers - inputs, inputs, body
                    elif b'|' in line and b'|[' not in line:
                        pc, op = line.decode().strip().split('|', 1)[1].split(': ', 1)
                        body.append((int(pc, 16), op.split(' //')[0]))
        assert proc.returncode == 0
    return classes, members, methods


class FacePatchTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + face.PATH, IMAGE])
        cls.helper = marble_face.compile_dex()
        cls.result = face.patch(cls.original, cls.helper)
        cls.extra, cls.additions, _ = dump(cls.helper)
        with ZipFile(BytesIO(cls.original)) as old, ZipFile(BytesIO(cls.result)) as new:
            cls.classes, cls.before, cls.old = dump(old.read('classes2.dex'))
            cls.merged, cls.after, cls.new = dump(new.read('classes2.dex'))

    def test_exact_dispatch_and_original_fallback(self):
        self.assertEqual(self.new.keys(), self.old.keys())
        self.assertTrue(set(DISPATCH) | {SETTER, '<init>' + ARGS + 'V'} <= self.old.keys())
        for sig, (base, count, body) in self.old.items():
            with self.subTest(method=sig):
                self.assertEqual(self.new[sig][:2], (base, count))
                code = self.new[sig][2]
                if sig == '<init>' + ARGS + 'V':
                    self.assertEqual(code[:-4], body[:-1])
                    self.assertEqual([op for pc, op in code[-4:]], [
                        f'invoke-static {{v3, v4}}, {HELPER}.create:{ARGS}{HELPER}',
                        'move-result-object v0', 'iput-object v0, v2, ' + FIELD, 'return-void'])
                elif sig == SETTER or sig in DISPATCH:
                    call = HELPER + '.' + sig.replace('(', ':(', 1)
                    if sig == SETTER:
                        tail = [f'invoke-virtual {{v0, v{base+1}}}, {call}']
                    else:
                        args = ', '.join(f'v{i}' for i in range(base, base+count))
                        tail = [f'move-object v{base}, v0', f'invoke-virtual/range {{{args}}}, {call}']
                        result = sig.split(')')[1]
                        if result == 'V':
                            tail.append('return-void')
                        else:
                            suffix = {'I': '', 'J': '-wide', '[I': '-object', INFO: '-object'}[result]
                            tail += [f'move-result{suffix} v0', f'return{suffix} v0']
                    skip = 2 + len(tail)
                    offset = code[skip][0]
                    self.assertEqual([op for pc, op in code[:skip]], [
                        f'iget-object v0, v{base}, {FIELD}', f'if-eqz v0, {offset:04x}', *tail])
                    # 原 enroll 有一个条件跳转，dexdump 将其目标显示成绝对 PC。
                    expected = [(pc + offset, re.sub(r'^(if-ne .*, )([0-9a-f]+)$',
                                 lambda m: m[1] + f'{int(m[2], 16)+offset:04x}', op)) for pc, op in body]
                    self.assertEqual(code[skip:], expected)
                else:
                    self.assertEqual(code, body)

    def test_access_hiddenapi_and_jar(self):
        self.assertEqual(self.merged, self.classes | self.extra)
        self.assertEqual(sum(bool(flags & 0x20) for _, flags in self.before.values()), 2396)
        expected = self.before | {k: (access, 2) for k, (access, _) in self.additions.items()}
        expected[MANAGER, 'mMarbleFace', HELPER] = (0x12, 2)
        self.assertEqual(self.after.keys(), expected.keys())
        for key in expected:
            self.assertEqual(self.after[key], expected[key], key)
        with ZipFile(BytesIO(self.original)) as old, ZipFile(BytesIO(self.result)) as new:
            self.assertEqual(new.namelist(), old.namelist())
            for name in old.namelist():
                if name != 'classes2.dex':
                    self.assertEqual(new.read(name), old.read(name))

    def test_refuse_wrong_inputs(self):
        with self.assertRaises(ValueError):
            face.patch(self.result, self.helper)
        for helper in (mock_dex(nested=PACKAGE + 'MarbleFaceOther;'), mock_dex(setter='setCallback()V')):
            with self.assertRaises(subprocess.CalledProcessError):
                face.patch(self.original, helper)
