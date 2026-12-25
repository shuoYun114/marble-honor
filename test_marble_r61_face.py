"""独立验证 r61 MarbleFace 的 27 个路由入口、原成员 hiddenapi 策略及全部安全行为。"""
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import marble_face_r61 as face
from r47_sim import metadata
from stage_r50_system import read
from test_marble_face_patch import dump

IMAGE = face.ROOT / 'linux-dsu/r59-connect/system.img'
PACKAGE = 'Lhihonor/android/security/facerecognition/'
MANAGER = PACKAGE + 'FaceRecognizeManagerImpl;'
HELPER = PACKAGE + 'MarbleFace;'
CALLBACK = MANAGER[:-1] + '$FaceRecognizeCallback;'
INFO = MANAGER[:-1] + '$FaceInfo;'
ABILITY = MANAGER[:-1] + '$FaceRecognitionAbility;'
FIELD = MANAGER + '.mMarbleFace:' + HELPER
ARGS = '(Landroid/content/Context;' + CALLBACK + ')'
SETTER = 'setCallback(' + CALLBACK + ')V'
DISPATCH = (
    'init()I', 'release()I', 'preEnroll()J', 'postEnroll()V',
    'enroll(II[BLandroid/view/Surface;)I', 'cancelEnroll(I)I',
    'getEnrolledFaceIDs()[I', 'getEnrolledFaceIDs(I)[I',
    'getFaceInfo(I)' + INFO, 'getFaceInfo(II)' + INFO, 'remove(II)I', 'remove(III)I',
    'authenticate(JILandroid/view/Surface;)I', 'cancelAuthenticate(J)I', 'getLockoutMode()I',
    'getHardwareSupportType()I', 'getFaceRecognitionAbility()' + ABILITY, 'getAngleDim()I',
    'getTotalAuthFailedTimes()I', 'resetTimeout()V', 'getRemainingNum()I', 'getRemainingTime()J',
    'rename(ILjava/lang/String;)I', 'rename(IILjava/lang/String;)I', 'setEnrollInfo([I)I',
)


ENTRIES = ('create' + ARGS + HELPER, SETTER, *DISPATCH)


def mock_dex(missing=None, nested=PACKAGE + 'MarbleFace$Listener;'):
    with TemporaryDirectory() as tmp:
        src, inner, dex = (Path(tmp) / s for s in ('outer.smali', 'inner.smali', 'mock.dex'))
        code = f'.class final {HELPER}\n.super Ljava/lang/Object;\n'
        for sig in ENTRIES:
            if sig != missing:
                method = 'static ' + sig if sig == ENTRIES[0] else sig
                code += f'.method {method}\n.locals 1\nconst/4 v0, 0x0\nthrow v0\n.end method\n'
        src.write_text(code)
        inner.write_text(f'.class final {nested}\n.super Ljava/lang/Object;\n.field private id:I\n')
        subprocess.run(['java', '-cp', face.JADX, 'com.android.tools.smali.smali.Main',
                        'assemble', src, inner, '-o', dex], check=True)
        return dex.read_bytes()


class FaceR61BehaviorTests(TestCase):
    def test_all_behavior_cases(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            face.compile_java(root)
            subprocess.run(['javac', '--release', '11', '-cp', root, '-d', root,
                            face.HERE / 'FaceBehavior.java'], check=True)
            for case in ('scope', 'ability', 'failureTracking', 'rename', 'challenge',
                         'enroll', 'cancelEnroll', 'remove', 'auth', 'stale', 'policy', 'mismatch',
                         'removeNotice', 'removeFailure', 'removeReenroll', 'removeTimeout', 'consumer',
                         'releaseInId', 'replaceInId', 'throwInId', 'reenter', 'weak',
                         'five', 'fallback', 'clock', 'cold', 'communication',
                         'death', 'noService', 'authTimeout', 'enrollTimeout', 'ignoreReturn',
                         'lateRemoval', 'lateTimeout', 'commit', 'reuse', 'names',
                         'roi', 'lockCallback', 'lateService', 'syncThrow', 'transientList',
                         'credentialReset'):
                with self.subTest(case=case):
                    subprocess.run(['java', '-ea', '-cp', root,
                                    'hihonor.android.security.facerecognition.FaceBehavior', case],
                                   check=True, timeout=15)


class FaceR61PatchTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = (read(IMAGE, face.JAR) if IMAGE.is_file()
                        else (face.ROOT / 'linux-dsu/face60/framework-magic.jar').read_bytes())
        cls.helper = face.compile_dex()
        cls.result = face.patch(cls.original, cls.helper)
        cls.extra, cls.additions, _ = dump(cls.helper)
        with ZipFile(BytesIO(cls.original)) as old, ZipFile(BytesIO(cls.result)) as new:
            cls.classes, cls.before, cls.old = dump(old.read('classes2.dex'))
            cls.merged, cls.after, cls.new = dump(new.read('classes2.dex'))

    def test_pins_and_tree(self):
        self.assertEqual(sha256(self.helper).hexdigest(), face.DEX)
        self.assertEqual(sha256(self.result).hexdigest(), face.TARGET)
        self.assertEqual(sha256(metadata(self.result)).hexdigest(), face.TREE_TARGET)

    def test_exact_27_entries_and_original_fallback(self):
        self.assertEqual(len(DISPATCH) + 2, 27)
        self.assertEqual(self.new.keys(), self.old.keys())
        self.assertTrue(set(DISPATCH) | {SETTER, '<init>' + ARGS + 'V'} <= self.old.keys())
        for sig, (base, count, body) in self.old.items():
            with self.subTest(method=sig):
                self.assertEqual(self.new[sig][:2], (base, count))
                code = self.new[sig][2]
                if sig == '<init>' + ARGS + 'V':
                    self.assertEqual(code[:-4], body[:-1])
                    self.assertEqual([op for _, op in code[-4:]], [
                        f'invoke-static {{v3, v4}}, {HELPER}.create:{ARGS}{HELPER}',
                        'move-result-object v0', 'iput-object v0, v2, ' + FIELD, 'return-void'])
                elif sig == SETTER or sig in DISPATCH:
                    call = HELPER + '.' + sig.replace('(', ':(', 1)
                    if sig == SETTER:
                        tail = [f'invoke-virtual {{v0, v{base+1}}}, {call}']
                    else:
                        args = ', '.join(f'v{i}' for i in range(base, base + count))
                        tail = [f'move-object v{base}, v0', f'invoke-virtual/range {{{args}}}, {call}']
                        result = sig.split(')')[1]
                        if result == 'V':
                            tail.append('return-void')
                        else:
                            suffix = {'I': '', 'J': '-wide', '[I': '-object', INFO: '-object', ABILITY: '-object'}[result]
                            tail += [f'move-result{suffix} v0', f'return{suffix} v0']
                    skip = 2 + len(tail)
                    offset = code[skip][0]
                    self.assertEqual([op for _, op in code[:skip]], [
                        f'iget-object v0, v{base}, {FIELD}', f'if-eqz v0, {offset:04x}', *tail])
                    # 原分支内的条件跳转目标会随新增前言统一后移 offset。
                    def shift_branch(op):
                        return re.sub(r'^(if-[a-z]+ .*, )([0-9a-f]+)$',
                                      lambda m: m[1] + f'{int(m[2], 16) + offset:04x}', op)
                    expected = [(pc + offset, shift_branch(op)) for pc, op in body]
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
        with self.assertRaises(subprocess.CalledProcessError):
            face.patch(self.original, mock_dex(nested=PACKAGE + 'MarbleFaceOther;'))

    def test_constructor_service_boundaries(self):
        # 直接核对合并后 DEX 的原厂控制流，覆盖空 Binder、空接口、死亡通知注册异常和未捕获异常。
        code = dict(self.new['<init>' + ARGS + 'V'][2])
        self.assertIn('$ServiceHolder;.-$$Nest$smgetInstance:', code[10])
        self.assertIn('$ServiceHolder;.-$$Nest$minit:', code[14])
        self.assertIn('MarbleFace;.create:', code[28])
        with TemporaryDirectory() as tmp, ZipFile(BytesIO(self.result)) as jar:
            path = Path(tmp) / 'classes2.dex'
            path.write_bytes(jar.read(path.name))
            dis = subprocess.check_output(['dexdump', '-d', path], errors='replace')
        def method(sig):
            return dis.split('hihonor.android.security.facerecognition.FaceRecognizeManagerImpl' + sig, 1)[1].split('positions ', 1)[0]
        init = method('$ServiceHolder.<init>:()V')
        self.assertIn(';.getFaceRecognizeService:', init)
        self.assertRegex(init, r'000d: return-void\s+catches\s+: \(none\)')
        service = method('$ServiceHolder.getFaceRecognizeService:()')
        self.assertIn('"facerecognition"', service)
        self.assertIn('000b: if-nez v0, 0019', service)
        self.assertIn('0017: const/4 v1, #int 0', service)
        self.assertIn('0018: return-object v1', service)
        self.assertIn('0021: if-nez v1, 002d', service)
        self.assertIn('002c: goto 0042', service)
        self.assertIn(';.linkToDeath:', service)
        self.assertRegex(service, r'Landroid/os/RemoteException; -> 0x0038')
        self.assertIn('0038: move-exception', service)
        self.assertIn('0042: iget-object', service)
        self.assertIn('throw ', service)
        self.assertRegex(method('.<init>:' + ARGS + 'V'), r'return-void\s+catches\s+: \(none\)')

    def test_each_missing_entry(self):
        with TemporaryDirectory() as tmp, ZipFile(BytesIO(self.original)) as jar:
            base, helper, out = (Path(tmp) / n for n in ('base.dex', 'helper.dex', 'out.dex'))
            base.write_bytes(jar.read('classes2.dex'))
            subprocess.run(['javac', '-cp', face.JADX, '-d', tmp, *face.COMMON, face.PATCHER], check=True)
            cmd = ['java', '-Xmx1g', '-cp', f'{face.JADX}:{tmp}', 'FacePatch', base, helper, out]
            for missing in (None, *ENTRIES):
                with self.subTest(missing=missing):
                    helper.write_bytes(mock_dex(missing))
                    result = subprocess.run(cmd, capture_output=True, text=True)
                    if missing is None:
                        self.assertEqual(result.returncode, 0, result.stderr)
                    else:
                        self.assertNotEqual(result.returncode, 0)
                        self.assertEqual(result.stderr.splitlines()[0], 'Exception in thread "main" '
                                         'java.lang.IllegalArgumentException: 缺少可调用的 MarbleFace.' + missing)
