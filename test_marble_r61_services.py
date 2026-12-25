"""验证 r61 合并后的 services.jar 与 telephony-common.jar 完整保留稳定性与兼容补丁。"""
from hashlib import sha1, sha256
from io import BytesIO
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from struct import unpack_from
from zlib import adler32
import marble_freezer_commit as freezer
import marble_services_r61 as svc
from r47_sim import metadata
from stage_r50_system import read

ROOT = Path(__file__).resolve().parent
R58_SYSTEM = ROOT / 'linux-dsu/r58-background-trial/system.img'
RTI_SYSTEM = ROOT / 'linux-dsu/radio-touch-ims-preflight/system.img'


class ServicesR61Tests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.r58_srv = svc.read_baseline(R58_SYSTEM, svc.SERVICES)
        cls.rti_srv = read(RTI_SYSTEM, svc.SERVICES) if RTI_SYSTEM.is_file() else freezer.patch(cls.r58_srv)
        cls.merged_srv, cls.merged_srv_tree = svc.build_services_from_r58(cls.r58_srv)
        cls.r58_tel = svc.read_baseline(R58_SYSTEM, svc.TELEPHONY)
        cls.r58_tel_tree = svc.read_baseline(R58_SYSTEM, svc.TELEPHONY_TREE)
        cls.merged_tel, cls.merged_tel_tree = svc.build_telephony_from_r58(cls.r58_tel, cls.r58_tel_tree)

    def test_services_merges_freezer_face_and_crossdevice(self):
        self.assertEqual(sha256(self.merged_srv).hexdigest(), svc.SERVICES_TARGET)
        self.assertEqual(metadata(self.merged_srv), self.merged_srv_tree)
        self.assertEqual(sha256(self.merged_srv_tree).hexdigest(), svc.SERVICES_TREE_TARGET)
        self.assertEqual(svc.merge_services(self.rti_srv), self.merged_srv)

        with ZipFile(BytesIO(self.rti_srv)) as old, ZipFile(BytesIO(self.merged_srv)) as new:
            self.assertEqual(old.namelist(), new.namelist())
            edits = {'classes.dex': (0x6357de, 0x6357ee), 'classes3.dex': (0x26ea64, 0x26ea66),
                     'classes4.dex': (0x1634b0, 0x1634bc)}
            for name in old.namelist():
                before, after = old.read(name), new.read(name)
                if name in edits:
                    start, end = edits[name]
                    self.assertEqual(before[:8], after[:8])
                    if name != 'classes.dex':
                        self.assertEqual(before[32:start], after[32:start])
                        self.assertEqual(before[end:], after[end:])
                    self.assertEqual(after[12:32], sha1(after[32:]).digest())
                    self.assertEqual(unpack_from('<I', after, 8)[0], adler32(after[12:]))
                    with TemporaryDirectory() as tmp:
                        dex = Path(tmp) / name
                        dex.write_bytes(after)
                        subprocess.run(['dexdump', '-c', dex], check=True, capture_output=True)
                        if name == 'classes.dex':
                            code = disassemble(dex)
                if name == 'classes.dex':
                    self.assertEqual(sha256(before).hexdigest(), freezer.DEX_TARGET)
                    self.assertEqual(before[start:end], bytes.fromhex('5410 4e42 1a07 f8c5 6e20 4909 7000 0a00'))
                    key = ('com.android.server.SystemServer.startOtherServices:'
                           '(Lcom/android/server/utils/TimingsTraceAndSlog;)V')
                    ops = code[key][0]
                    expected = [
                        'sget-object v0, Landroid/hardware/biometrics/face/IFace;.DESCRIPTOR:Ljava/lang/String;',
                        'invoke-static {v0}, Landroid/os/ServiceManager;.getDeclaredInstances:(Ljava/lang/String;)[Ljava/lang/String;',
                        'move-result-object v0', 'array-length v0, v0', 'nop',
                    ]
                    pc = one(ops, 'IFace;.DESCRIPTOR:')
                    self.assertEqual([op for addr, op in ops.items() if pc <= addr < pc + 8], expected)
                elif name == 'classes3.dex':
                    self.assertEqual(sha256(before).hexdigest(), 'f82fcd15b0a3c653d61f5ae2783c44ebd6e85702c98db806f8b671967206ce20')
                    self.assertEqual(sha256(after).hexdigest(), '0afda303f51461d615dd97a2fbcf4f1eb7171c4960906e3a60389d835c34f9e0')
                    self.assertEqual(before[start:end], bytes.fromhex('0a00'))
                    self.assertEqual(after[start:end], bytes.fromhex('1210'))
                    with self.assertRaises(ValueError):
                        svc._enable_double_tap(after)
                elif name == 'classes4.dex':
                    self.assertEqual(sha256(before).hexdigest(), 'cff53cdb0fe2313f5eb09a2a9d8e5621a7a818359ab2b724ef2eb9aa2a214585')
                    self.assertEqual(after[start:end], bytes.fromhex('1c01 8d01 0000 0000 0000 0000'))
                    def word(pos):
                        return unpack_from('<I', after, pos)[0]
                    index = unpack_from('<H', after, start + 2)[0]
                    self.assertEqual(index, 0x18d)
                    string_id = word(word(0x44) + 4 * index)
                    pos = word(word(0x3c) + 4 * string_id)
                    descriptor = b'Landroid/pc/ICrossDeviceService$Stub;'
                    self.assertEqual(after[pos:pos + len(descriptor) + 2], bytes([len(descriptor)]) + descriptor + b'\0')
                else:
                    self.assertEqual(before, after, name)

    def test_double_tap_capability_observer_and_wake_key(self):
        with TemporaryDirectory() as tmp, ZipFile(BytesIO(self.merged_srv)) as jar:
            path = Path(tmp) / 'classes3.dex'
            path.write_bytes(jar.read(path.name))
            code = disassemble(path)
        config = code[POWER + 'readConfigurationLocked:()V'][0]
        self.assertIn('Resources;.getBoolean:(I)Z', config[0xc5])
        self.assertEqual(config[0xc8], 'const/4 v0, #int 1')
        self.assertIn('.mSupportsDoubleTapWakeConfig:Z', config[0xc9])
        ready = code[POWER + 'systemReady:()V'][0]
        self.assertIn('"double_tap_to_wake"', ready[0x21f])
        self.assertIn('.registerContentObserver:', ready[0x227])
        update = code[POWER + 'updateSettingsLocked:()V'][0]
        self.assertIn('.mSupportsDoubleTapWakeConfig:Z', update[0x7f])
        self.assertEqual(update[0x81], 'if-eqz v1, 0098')
        self.assertIn('"double_tap_to_wake"', update[0x83])
        self.assertIn('Settings$Secure;.getIntForUser:', update[0x85])
        self.assertEqual(update[0x8f], 'if-eq v2, v1, 0098')
        self.assertIn('.mDoubleTapWakeEnabled:Z', update[0x91])
        self.assertIn('.nativeSetPowerMode:(IZ)Z', update[0x95])
        queue = code[WINDOW + 'interceptKeyBeforeQueueing:(Landroid/view/KeyEvent;I)I'][0]
        self.assertEqual(queue[0x14], 'and-int/lit8 v5, v0, #int 1')
        self.assertIn('KeyEvent;.isWakeKey:()Z', queue[0x18])
        self.assertIn('.isWakeKeyWhenScreenOff:(I)Z', queue[0x10e])
        self.assertEqual(queue[0x56e], 'if-eqz v15, 0578')
        self.assertIn('.wakeUpFromWakeKey:', queue[0x575])
        self.assertIn('WindowWakeUpPolicy;.wakeUpFromKey:', code[WINDOW + 'wakeUpFromWakeKey:(IJIZI)V'][0][0x46])

    def test_telephony_matches_radio_touch_ims_byte_for_byte(self):
        if RTI_SYSTEM.is_file():
            self.assertEqual(self.merged_tel, read(RTI_SYSTEM, svc.TELEPHONY))
            self.assertEqual(self.merged_tel_tree, read(RTI_SYSTEM, svc.TELEPHONY_TREE))
        self.assertEqual(sha256(self.merged_tel).hexdigest(),
                         '5f6e2cf79ea3f4b3d23f5be34260764d3a8bb006481e3642042f4fdfd48ba325')
        self.assertEqual(sha256(self.merged_tel_tree).hexdigest(),
                         '0c000ac1cf0afafa0ed0495216ba8089b959a296072248e5fc64807389f53776')
        self.assertEqual(metadata(self.merged_tel), self.merged_tel_tree)

    def test_apply_to_real_baseline_files(self):
        r59 = ROOT / 'linux-dsu/r59-connect/system.img'
        with TemporaryDirectory() as tmp:
            tree = Path(tmp)
            for rel, data in ((svc.SERVICES, svc.read_baseline(r59, svc.SERVICES)),
                              (svc.SERVICES_TREE, svc.read_baseline(r59, svc.SERVICES_TREE)),
                              (svc.TELEPHONY, self.r58_tel), (svc.TELEPHONY_TREE, self.r58_tel_tree)):
                path = tree / rel
                path.parent.mkdir(parents=True, exist_ok=True)
                path.write_bytes(data)
            svc.apply(tree)
            for rel, expected in ((svc.SERVICES, self.merged_srv), (svc.SERVICES_TREE, self.merged_srv_tree),
                                  (svc.TELEPHONY, self.merged_tel), (svc.TELEPHONY_TREE, self.merged_tel_tree)):
                self.assertEqual((tree / rel).read_bytes(), expected)

    def test_session_patch_and_each_missing_group(self):
        with TemporaryDirectory() as tmp, ZipFile(BytesIO(self.merged_srv)) as jar:
            dex = Path(tmp) / 'classes.dex'
            dex.write_bytes(jar.read(dex.name))
            patched = disassemble(dex)
            for check in CHECKS:
                check(patched)
            previous = svc.read_baseline(ROOT / 'linux-dsu/r59-connect/system.img', svc.SERVICES)
            with ZipFile(BytesIO(previous)) as old:
                dex.write_bytes(old.read(dex.name))
            original = disassemble(dex)
            for check in CHECKS:
                with self.subTest(check=check.__name__), self.assertRaises(AssertionError):
                    check(original)
            with ZipFile(BytesIO(self.rti_srv)) as rti:
                source = svc._patch_classes_dex(rti.read(dex.name))
            for group, check in zip(('close', 'start', 'queue', 'clients'), CHECKS, strict=True):
                with self.subTest(group=group):
                    dex.write_bytes(svc.session.rewrite(source, omit=group))
                    code = disassemble(dex)
                    with self.assertRaises(AssertionError):
                        check(code)
                    for remaining in CHECKS:
                        if remaining is not check:
                            remaining(code)

    def test_java_session_replay(self):
        with TemporaryDirectory() as tmp:
            subprocess.run(['javac', '--release', '11', '-d', tmp,
                            svc.session.HERE / 'SessionReplay.java'], check=True)
            subprocess.run(['java', '-ea', '-cp', tmp, 'SessionReplay'], check=True, timeout=15)

    def test_reject_wrong_inputs(self):
        with self.assertRaises(ValueError):
            svc.merge_services(self.r58_srv)
        with self.assertRaises(ValueError):
            svc.build_services_from_r58(self.merged_srv)


SENSORS = 'com.android.server.biometrics.sensors.'
POWER = 'com.android.server.power.PowerManagerService.'
WINDOW = 'com.android.server.policy.PhoneWindowManager.'
FACE = SENSORS + 'face.aidl.'
SWITCH = SENSORS + 'BiometricScheduler$UserSwitchClientCallback.'
REMOTE = 'Landroid/os/RemoteException;'
RUNTIME = 'Ljava/lang/RuntimeException;'


def disassemble(dex):
    """保留真实指令地址、分支目标和每个异常表区间，忽略可变的常量池索引。"""
    result = {}
    with subprocess.Popen(['dexdump', '-d', dex], stdout=subprocess.PIPE, text=True, errors='replace') as proc:
        body = None
        for line in proc.stdout:
            if '|[' in line:
                key = line.split('] ', 1)[1].strip()
                body = None
                if key.startswith((FACE, SWITCH, 'com.android.server.SystemServer.startOtherServices:',
                                   POWER + 'readConfigurationLocked:', POWER + 'systemReady:', POWER + 'updateSettingsLocked:',
                                   WINDOW + 'interceptKeyBeforeQueueing:', WINDOW + 'wakeUpFromWakeKey:')):
                    body = result[key] = ({}, [])
            elif body is not None:
                if '|' in line:
                    pc, op = line.split('|', 1)[1].strip().split(': ', 1)
                    body[0][int(pc, 16)] = op.split(' //')[0]
                elif 'positions ' in line:
                    body = None
                elif ' - 0x' in line:
                    start, end = (int(s, 16) for s in line.split(' - '))
                    body[1].append((start, end, {}))
                elif ' -> 0x' in line:
                    typ, addr = line.strip().split(' -> ')
                    body[1][-1][2][typ] = int(addr, 16)
    if proc.returncode:
        raise ValueError('反汇编失败')
    return result


def method(code, name):
    return code[(SWITCH if name.startswith(('lambda$onClientFinished', 'marbleAbort')) else FACE) + name]


def one(ops, needle):
    hits = [pc for pc, op in ops.items() if needle in op]
    if len(hits) != 1:
        raise AssertionError(f'{needle} 调用点不唯一 {hits}')
    return hits[0]


def guarded(body, call):
    ops, tries = body
    pc = one(ops, call)
    handlers = [h for start, end, h in tries if start <= pc < end]
    if len(handlers) != 1 or REMOTE not in handlers[0] or handlers[0].get(RUNTIME) != handlers[0][REMOTE]:
        raise AssertionError(f'{call} 缺双异常同出口保护 {handlers}')
    handler = handlers[0][REMOTE]
    if not ops[handler].startswith('move-exception '):
        raise AssertionError('异常跳转未进入处理分支')
    if any('Slog;.' in op and 'Throwable' in op for op in ops.values()):
        raise AssertionError('异常详情可能带有敏感数据')
    return pc


def check_close(code):
    body = method(code, 'Sensor$1$1.onHardwareUnavailable:()V')
    pc = guarded(body, 'ISession;.close:()V')
    ops = body[0]
    assert one(ops, 'AidlSession;.getSession:') < pc < one(ops, 'iput-object')
    assert 'mCurrentSession:' in ops[one(ops, 'iput-object')]
    assert one(ops, '.getStopUserClient:') < pc
    warnings = [addr for addr, op in ops.items() if 'Slog;.w:' in op]
    assert len(warnings) == 2 and warnings[0] < pc < warnings[1]
    assert all('Throwable' not in op for op in ops.values())
    run = method(code, 'Sensor$1$1.run:()V')[0]
    assert one(run, '.marbleCurrent:') < one(run, '.getStopUserClient:') < one(run, '.onUserStopped:')
    current = method(code, 'Sensor$1$1.marbleCurrent:()Lcom/android/server/biometrics/sensors/face/aidl/AidlSession;')[0]
    assert one(current, '.getHalSessionCallback:') < one(current, '.marbleOwner:') < one(current, 'if-ne ')
    closed = method(code, 'AidlResponseHandler.onSessionClosed:()V')[0]
    assert one(closed, 'instance-of') < one(closed, 'Handler;.post:')
    error = method(code, 'AidlResponseHandler.lambda$onError$4:(IILcom/android/server/biometrics/sensors/ErrorConsumer;)V')[0]
    assert one(error, '.marbleCurrent:') < one(error, '.onHardwareUnavailable:') < one(error, 'ErrorConsumer;.onError:')


def check_start(code):
    body = method(code, 'FaceStartUserClient.startHalOperation:()V')
    pc = guarded(body, 'IFace;.createSession:')
    ops = body[0]
    assert guarded(body, 'IFace;.getInterfaceVersion:') < pc
    assert ops[pc + 3] == 'move-result-object v2'
    assert ops[pc + 4].startswith('if-eqz v2, ')
    failure = int(ops[pc + 4].split(', ')[1], 16)
    assert failure < pc and 'const-string' in ops[failure]
    assert ops[pc + 6].endswith('ISession;.asBinder:()Landroid/os/IBinder;')
    assert ops[2] == 'const/4 v1, #int 0'
    finished = [op for op in ops.values() if 'ClientMonitorCallback;.onClientFinished:' in op]
    assert len(finished) == 3 and ['v7, v1}' in op for op in finished] == [True, False, True]


def check_queue(code):
    ops = method(code, 'lambda$onClientFinished$0:(Lcom/android/server/biometrics/sensors/BaseClientMonitor;Z)V')[0]
    call = one(ops, '.marbleAbort:')
    assert ops[0x4a] == 'monitor-exit v0' and int(ops[0x4b].split()[-1], 16) == call
    assert 'invoke-static {v2, v4, v5}' in ops[call]
    resume = int(ops[call + 3].split()[-1], 16)
    assert ops[resume].startswith('if-eqz v5,')
    assert int(ops[call - 1].split()[-1], 16) == resume
    assert one(ops, '.isFor:') < one(ops, '.checkCurrentUserAndStartNextOperation:')
    abort = method(code, 'marbleAbort:(Lcom/android/server/biometrics/sensors/BiometricScheduler;Lcom/android/server/biometrics/sensors/BaseClientMonitor;Z)V')[0]
    assert one(abort, 'FaceStartUserClient;') < one(abort, '.mPendingOperations:')
    assert one(abort, 'FaceStopUserClient;') < one(abort, 'Deque;.poll:') < one(abort, '.abort:')
    assert abort[0].startswith('if-nez ') and abort[int(abort[0].split(', ')[1], 16)] == 'return-void'


CALLS = {'FaceStopUserClient': 'close', 'FaceRevokeChallengeClient': 'revokeChallenge',
         'FaceGenerateChallengeClient': 'generateChallenge', 'FaceRemovalClient': 'removeEnrollments'}


def check_clients(code):
    for client, call in CALLS.items():
        body = method(code, client + '.startHalOperation:()V')
        guarded(body, 'ISession;.' + call + ':')
        one(body[0], '.onClientFinished:')
    for client, helper, calls in (('FaceEnrollClient', 'doEnroll', ['enrollWithContext', 'enrollWithOptions']),
                                  ('FaceAuthenticationClient', 'doAuthenticate', ['authenticateWithContext'])):
        guarded(method(code, client + '.startHalOperation:()V'), ';.' + helper + ':')
        guarded(method(code, client + '.stopHalOperation:()V'), 'ICancellationSignal;.cancel:')
        # 无上下文的同步调用只经上面的私有方法进入，异步操作须在各自回调内保护。
        for call in ['onContextChanged', *calls, helper[2:].lower()]:
            needle = 'ISession;.' + call + ':'
            [(name, body)] = [(k, b) for k, b in code.items() if k.startswith(FACE + client + '.')
                              and any(needle in op for op in b[0].values())]
            if call == helper[2:].lower():
                assert '.' + helper + ':' in name
            else:
                guarded(body, needle)


CHECKS = (check_close, check_start, check_queue, check_clients)
