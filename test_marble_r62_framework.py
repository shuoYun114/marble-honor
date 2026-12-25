"""从实际生成的 JAR 回读指令。只回放路由和返回值判断，不模拟任何人脸比对。"""
from hashlib import sha256
from io import BytesIO
import json
import operator
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

from build_marble_glass import BASE, ROOT
from marble_image import Image
import marble_framework_r62 as m

FINGERPRINT = m.SENSORS + 'fingerprint/aidl/FingerprintProvider'


def method(source, signature):
    start = source.index(' ' + signature)
    return source[source.rindex('.method ', 0, start):source.index('.end method', start)]


def run(body, regs, methods, stops=()):
    # 使用回读的分支目标和常量，未知指令或外部调用一律失败。
    lines = [s.strip() for s in body.splitlines() if s.strip() and not s.strip().startswith(('#', '.'))]
    pc = 0
    while pc < len(lines):
        line = lines[pc]
        pc += 1
        if line.startswith(':'):
            continue
        for stop in stops:
            if stop in line:
                return stop
        op, _, rest = line.partition(' ')
        args = rest.split(', ')
        dest = args[0]
        if op.startswith('invoke-'):
            name, signature = rest.split('->')[1].split('(')
            keys = rest[1:rest.index('}')]
            if ' .. ' in keys:
                first, last = keys.split(' .. ')
                keys = [first[0] + str(i) for i in range(int(first[1:]), int(last[1:]) + 1)]
            else:
                keys = keys.split(', ') if keys else []
            # 按签名取参数，长整型和双精度浮点型各占两个寄存器。
            types = re.findall(r'\[*(?:L[^;]+;|[A-Z])', signature.split(')')[0])
            if not op.startswith('invoke-static'):
                types.insert(0, 'this')
            values = []
            i = 0
            for kind in types:
                values.append(regs[keys[i]])
                i += 2 if kind in ('J', 'D') else 1
            if i != len(keys):
                raise AssertionError(line)
            result = methods[name](*values)
        elif op.startswith('move-result'):
            regs[dest] = result
        elif op in ('move/from16', 'move-wide/from16', 'move', 'move-wide', 'move-object', 'move-object/from16'):
            regs[dest] = regs[args[1]]
        elif op.startswith('const-string'):
            regs[dest] = json.loads(rest.split(', ', 1)[1])
        elif op in ('const/4', 'const/16', 'const-wide/16', 'const-wide/high16'):
            regs[dest] = int(args[1].removesuffix('L'), 0)
        elif op == 'const-class':
            regs[dest] = args[1]
        elif op == 'check-cast':
            continue
        elif op == 'instance-of':
            regs[dest] = methods[op](regs[args[1]], args[2])
        elif op == 'new-instance':
            regs[dest] = object()
        elif op == 'array-length':
            regs[dest] = len(regs[args[1]])
        elif op == 'aget-object':
            regs[dest] = regs[args[1]][regs[args[2]]]
        elif op.startswith('iget'):
            regs[dest] = regs[args[1]][args[2].split('->')[1].split(':')[0]]
        elif op.startswith('iput'):
            regs[args[1]][args[2].split('->')[1].split(':')[0]] = regs[dest]
        elif op == 'sget-object':
            regs[dest] = regs[args[1].split('->')[1].split(':')[0]]
        elif op == 'cmp-long':
            a, b = regs[args[1]], regs[args[2]]
            regs[dest] = (a > b) - (a < b)
        elif op.startswith('if-'):
            left = regs[dest]
            right = 0 if op.endswith('z') else regs[args[1]]
            if getattr(operator, op[3:].removesuffix('z'))(0 if left is None else left, right):
                pc = lines.index(args[-1])
        elif op == 'return-void':
            return
        elif op in ('return', 'return-object', 'return-wide'):
            return regs[dest]
        else:
            raise AssertionError(line)
    raise AssertionError('未返回或跳到目标')


class FrameworkTests(TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        root = Path(tmp.name)
        subprocess.run(['javac', '-cp', m.JADX, '-d', root, *m.COMMON, m.HERE / 'SessionDex.java'], check=True)
        cls.jars, cls.old, cls.new = {}, {}, {}
        for path, (_, names) in m.INPUTS.items():
            image = Image(BASE if path == m.FRAMEWORK else ROOT / 'r61-marble')
            original = image.dump(path)
            if image.dump(path + '.fsv_meta') != m.metadata(original):
                raise AssertionError(f'原始校验树不一致 {path}')
            patched = m.patch(path, original)
            cls.jars[path] = original, patched
            if path == m.services.SERVICES:
                names = (*names, FINGERPRINT)
            for jar, table in ((original, cls.old), (patched, cls.new)):
                dex = root / 'classes.dex'
                with ZipFile(BytesIO(jar)) as archive:
                    dex.write_bytes(archive.read('classes.dex'))
                smali = root / (Path(path).stem + ('-old' if table is cls.old else '-new'))
                subprocess.run(['java', '-cp', f'{m.JADX}:{root}', 'SessionDex', 'read', dex, smali,
                                *(f'L{name};' for name in names)], check=True)
                for name in names:
                    table[name] = (smali / (name + '.smali')).read_text()

    def test_artifacts_and_other_entries(self):
        for path, (before, after) in self.jars.items():
            self.assertEqual(sha256(after).hexdigest(), m.TARGETS[path])
            self.assertEqual(sha256(m.metadata(after)).hexdigest(), m.TARGETS[path + '.fsv_meta'])
            with ZipFile(BytesIO(before)) as a, ZipFile(BytesIO(after)) as b:
                self.assertEqual(a.namelist(), b.namelist())
                for entry in a.namelist():
                    if entry != 'classes.dex':
                        self.assertEqual(a.read(entry), b.read(entry))
            with self.assertRaises(ValueError):
                m.patch(path, after)

    def test_hidden_api_and_access(self):
        def flags(jar):
            with ZipFile(BytesIO(jar)) as archive:
                classes, members = m._policies(archive.read('classes.dex'))
            self.assertEqual(len(members), 95086)
            return classes, {k: v[:2] for k, v in members.items()}
        a, b = self.jars[m.FRAMEWORK]
        self.assertEqual(flags(a), flags(b))

    def identify(self, name, *, code=2, authority='com.hihonor.systemmanager.BlockRulesProvider',
                 package='com.android.settings', caller='com.android.settings.deviceinfo.DeviceNameController',
                 function='getDeviceNameContentCheckResult', action='textIdentify', extras=None, old=False):
        body = method((self.old if old else self.new)[m.CLIENT],
                      'call(Ljava/lang/String;Ljava/lang/String;Landroid/os/Bundle;)')
        client = {'mAuthority': authority}
        bundle = {'result': code, 'another': 94} if code is not None else None
        called = []
        stack = [('android.content.ContentProviderClient', 'call'), (caller, function)]
        regs = dict(p0=client, p1=action, p2=name, p3=extras)
        result = run(body[body.index('iget-object'):], regs, {
            'call': lambda *args: called.append(args) or bundle, 'equals': operator.eq,
            'currentPackageName': lambda: package, 'getInt': dict.__getitem__, 'putInt': dict.__setitem__,
            '<init>': lambda obj: None, 'getStackTrace': lambda obj: stack,
            'getClassName': operator.itemgetter(0), 'getMethodName': operator.itemgetter(1),
            'getBytes': str.encode, 'matches': lambda value, pattern: bool(re.fullmatch(pattern, value)),
        })
        self.assertEqual(called, [(client, authority, action, name, extras)])
        self.assertIs(result, bundle)
        if result is not None:
            self.assertEqual(result['another'], 94)
            return result['result']

    def test_device_name_normal_and_rollback(self):
        self.assertEqual(self.identify('AAK1', old=True), 2)
        for name in ('AAK1', '红米 12-Turbo', '手' * 10 + 'A1', 'Z', 'A' * 32, 'Q_2'):
            self.assertEqual(self.identify(name), 0, name)

    def test_device_name_invalid_stays_rejected(self):
        for name in (None, '', ' ', '_', '-X', 'A ', 'A' * 33, '手' * 11, 'A/B', 'A\n', 'A\0B', 'A\u202eB'):
            self.assertEqual(self.identify(name), 2, name)

    def test_device_name_preserves_provider_results(self):
        for code in (None, 0, 1, 3, 4, 5):
            self.assertEqual(self.identify('AAK1', code=code), code)

    def test_device_name_excludes_other_calls(self):
        for change in (dict(package='com.example'), dict(action='queryRules'), dict(extras={}),
                       dict(authority='com.example'), dict(function='checkHotspotName'),
                       dict(caller='com.android.settings.wifi.tether.WifiTetherSettings'),
                       dict(caller='com.android.settings.bluetooth.AudioSharingSettings')):
            self.assertEqual(self.identify('AAK1', **change), 2, change)

    def test_authenticate_routes_and_rollback(self):
        def route(source, **params):
            body = method(source[m.PROVIDER], 'lambda$scheduleAuthenticate$12(')
            start = body.index('iget-boolean v3, v1,')
            inputs = dict(v1={'mTestHalEnabled': False}, v0=0, p6=0, p8=False, p9=0, p11=True)
            return run(body[start:], inputs | params, {}, ('->isStrongBiometric(', 'move v9, v2'))
        self.assertEqual(route(self.new), '->isStrongBiometric(')
        self.assertEqual(route(self.old), 'move v9, v2')
        for params in (dict(v0=10), dict(p6=1 << 40), dict(p6=-1), dict(p8=True), dict(p9=10), dict(p11=False)):
            self.assertEqual(route(self.new, **params), 'move v9, v2', params)
        body = method(self.new[m.PROVIDER], 'lambda$scheduleAuthenticate$12(')
        self.assertLess(body.index('->getLockoutTracker('), body.index('FaceAuthenticationClient;-><init>'))
        self.assertLess(body.index('->scheduleForSensor('), body.index('->mIHnFaceRecognize:'))
        self.assertNotIn('->onAuthenticationSucceeded(', body)
        self.assertNotIn('iput-boolean v3', body)

    def test_caller_permissions_and_prepared_requests(self):
        prepared = method(self.new[m.WRAPPER], 'prepareForAuthentication(')
        self.assertEqual(prepared, method(self.old[m.WRAPPER], 'prepareForAuthentication('))
        self.assertIn('const/4 v9, 0x1', prepared)
        direct = method(self.new[m.WRAPPER], 'authenticate(')
        self.assertLess(direct.index('->authenticate_enforcePermission()'), direct.index('Utils;->isKeyguard('))
        self.assertNotIn('clearCallingIdentity', direct)
        self.assertIn('Landroid/os/Binder;->getCallingUid()I', direct)
        self.assertIn('Landroid/app/AppOpsManager;->checkPackage(ILjava/lang/String;)V', direct)
        for signature in ('getHalInstance(', 'getEnrolledFaces(', 'lambda$scheduleEnroll'):
            self.assertEqual(method(self.new[m.PROVIDER], signature), method(self.old[m.PROVIDER], signature))

    def test_keyguard_requires_package_owned_by_binder_uid(self):
        systemui = 'com.android.systemui'
        owners = {systemui: 10042, 'com.example': 10077}
        checks, scheduled = [], []

        def check_package(manager, uid, package):
            checks.append((manager, uid, package))
            if owners[package] != uid:
                raise PermissionError('包名与调用方不符')

        def authenticate(uid, package=systemui, internal=True):
            return run(method(self.new[m.WRAPPER], 'authenticate('),
                       {'p0': {'this$0': 'service'}, 'p1': object(), 'p2': 0, 'p4': object(), 'p5': package}, {
                'authenticate_enforcePermission': lambda wrapper: None, 'getOpPackageName': lambda opts: opts,
                'getContext': lambda service: 'context',
                'isKeyguard': lambda ctx, name: internal and name == systemui,
                'getCallingUid': lambda: uid,
                'getSystemService': lambda ctx, cls: {('context', 'Landroid/app/AppOpsManager;'): 'appops'}[ctx, cls],
                'checkPackage': check_package, '-$$Nest$fgetmRegistry': lambda service: 'registry',
                'getSingleProvider': lambda registry: {'first': 1, 'second': 'provider'},
                'intValue': int, 'setSensorId': lambda opts, sensor: None, '<init>': lambda *args: None,
                'scheduleAuthenticate': lambda *args: scheduled.append(args) or 51,
            })

        with self.assertRaises(PermissionError):
            authenticate(owners['com.example'])
        self.assertEqual(authenticate(0), -1)
        self.assertEqual(scheduled, [])
        self.assertEqual(authenticate(owners[systemui]), 51)
        self.assertEqual(scheduled[0][2:4], (0, 0))
        self.assertEqual(scheduled[0][5:], (systemui, 0, 1, 1))
        authenticate(owners['com.example'], 'com.example')
        authenticate(owners[systemui], internal=False)
        self.assertEqual([args[-2:] for args in scheduled[1:]], [(0, 0), (0, 0)])
        self.assertEqual(checks, [('appops', 10077, systemui), ('appops', 10042, systemui)])

    def test_interleaved_honor_and_native_cancellation(self):
        provider = dict(mTestHalEnabled=False, mIHnFaceRecognize='honor', mFaceSensors={1: 'face'},
                        mContext='context', mBiometricContext='bio', mAuthenticationStatsCollector=None,
                        mUsageStats=None, mAuthenticationStateListeners=None, mHonorToken=0)
        face = self.new[m.PROVIDER]
        clients, started, cancelled = {}, [], []
        calls = {
            'get': dict.__getitem__, 'getScheduler': lambda sensor: {'face': 'scheduler'}[sensor],
            'getUserId': lambda opts: 0, 'getSensorId': lambda opts: 1,
            'scheduleFaceUpdateActiveUserClient': lambda sensor, user: None,
            'isStrongBiometric': lambda sensor: False, 'readyToAuth': lambda *args: None,
            'getLockoutTracker': lambda *args: 'tracker', 'getLazySession': lambda sensor: 'session',
            'createLogger': lambda *args: 'logger', 'getCurrentStrength': lambda sensor: 255,
            '<init>': lambda instance, *args: clients.update({instance: args}),
            'scheduleForSensor': lambda owner, sensor, client, cb: started.append(('native', sensor, *clients[client][2:4])),
            'clearHonorRequest': lambda owner: run(method(face, 'clearHonorRequest()'), {'p0': owner}, {}),
            'cancelAuthenticate': lambda *args: cancelled.append(args),
            'cancelAuthenticationOrDetection': lambda *args: cancelled.append(args),
        }

        def start(token, request, op, result=0, keyguard=True):
            regs = dict(p0=provider, p1='options', p2=token, p3=request, p5='receiver', p6=op,
                        p8=False, p9=0, p10=1, p11=keyguard, mOpPackageName='original')
            run(method(face, 'lambda$scheduleAuthenticate$12('), regs,
                calls | {'authenticate': lambda *args: started.append(args) or result})

        def cancel(token, request):
            regs = dict(p0=provider, p1=1, p2=token, p3=request, mOpPackageName='changed')
            run(method(face, 'lambda$cancelAuthentication$13('), regs, calls)

        # 同令牌不同请求号、同请求号不同令牌均不能拦截。请求号的高位也要参与比较。
        token, other = object(), object()
        request, operation = (1 << 40) + 7, (1 << 44) + 3
        start(token, request, operation)
        active = provider.copy()
        start(token, 7, 0)
        self.assertEqual(provider, active)
        self.assertEqual(started, [('honor', operation, 7, 'original'), ('native', 1, token, 7)])
        cancel(token, 7)
        cancel(other, request)
        self.assertEqual(provider, active)
        cancel(token, request)
        self.assertEqual(provider['mHonorToken'], 0)
        self.assertEqual(provider['mHonorRequestId'], 0)
        self.assertEqual(provider['mOperationId'], -(1 << 63))
        cancel(token, request)
        self.assertEqual(cancelled, [('scheduler', token, 7), ('scheduler', other, request),
                                     ('honor', operation, 'original'), ('scheduler', token, request)])

        cancelled.clear()
        start(other, 21, 0)
        start(token, 22, 0, keyguard=False)
        cancel(token, 22)
        cancel(other, 21)
        self.assertEqual(cancelled, [('honor', 0, 'original'), ('scheduler', other, 21)])

        # 荣耀提交失败或收到终态后，即使复用同一对参数也只能取消原生请求。
        callbacks = self.new[m.HONOR_CALLBACK]
        self.assertEqual(method(callbacks, 'onAcquired('), method(self.old[m.HONOR_CALLBACK], 'onAcquired('))
        for terminal in (None, 'onAuthenticationFailed(', 'onAuthenticationSucceeded(', 'onError('):
            with self.subTest(terminal=terminal):
                cancelled.clear()
                start(token, request, operation, -1 if terminal is None else 0)
                if terminal:
                    regs = {'p0': {'this$0': provider}, 'p1': 3}
                    stop = '->-$$Nest$fgetmReceiver('
                    self.assertEqual(run(method(callbacks, terminal), regs, calls, (stop,)), stop)
                self.assertEqual(provider['mHonorToken'], 0)
                start(token, request, 0)
                cancel(token, request)
                self.assertEqual(cancelled, [('scheduler', token, request)])

    def test_template_source_and_hardware(self):
        body = method(self.new[m.WRAPPER], 'hasEnrolledFaces(')
        for check in ('hasEnrolledFaces_enforcePermission', 'INTERACT_ACROSS_USERS', 'getProviderForSensor'):
            self.assertLess(body.index(check), body.index('->getEnrolledFaces(II)'))
        self.assertIn('->hasEnrolledTemplates()', method(self.old[m.WRAPPER], 'hasEnrolledFaces('))
        self.assertNotIn('->hasEnrolledTemplates()', body)
        for count in (0, 1):
            value = run(body[body.index('invoke-interface {p0, p1, p2}'):],
                        dict(v0=0, p0=object(), p1=1, p2=0),
                        {'getEnrolledFaces': lambda _, s, u: {(1, 0): range(count)}[s, u], 'size': len})
            self.assertEqual(value, count)
        hardware = method(self.new[m.PROVIDER], 'isHardwareDetected(I)')
        self.assertIn('Sensor;->isHardwareDetected(Ljava/lang/String;)Z', hardware)
        self.assertNotIn('->is3DHardware()', hardware)
        self.assertNotIn('mTestHalEnabled', hardware)

    def test_face_still_schedules_invalidation_requester(self):
        signature = 'lambda$scheduleInvalidationRequest$4(II)V'
        body = method(self.new[m.PROVIDER], signature)
        self.assertEqual(body, method(self.old[m.PROVIDER], signature))
        self.assertIn('new-instance v0, L' + m.SENSORS + 'InvalidationRequesterClient;', body)
        face = dict(mContext='context', mHandler='handler', mBiometricContext='bio', mFaceSensors={1: 'face'})
        created, scheduled = [], []
        run(body, dict(p0=face, p1=10, p2=1), {
            'ofUnknown': lambda ctx, handler: 'logger', 'get': dict.__getitem__,
            'getFaceUtilsInstance': lambda sensor: sensor, '<init>': lambda *args: created.append(args),
            'scheduleForSensor': lambda *args: scheduled.append(args),
        })
        self.assertEqual(len(created), 1)
        self.assertEqual(created[0][1:], ('context', 10, 1, 'logger', 'bio', 'face'))
        self.assertEqual(scheduled, [(face, 1, created[0][0])])

    def test_fingerprint_invalidation_survives_recent_operation_15(self):
        self.assertEqual(self.new[FINGERPRINT], self.old[FINGERPRINT])
        body = method(self.new[FINGERPRINT], 'lambda$scheduleInvalidateAuthenticatorId$15(')
        self.assertIn('FingerprintInvalidationClient;-><init>', body)
        finger = dict(mContext='context', mFingerprintSensors={0: 'finger'}, mAuthenticationStatsCollector=None,
                      mBiometricContext='bio')
        callback = object()
        created, submitted = [], []
        run(body, dict(p0=finger, p1=0, p2=10, p3=callback), {
            'get': dict.__getitem__, 'getLazySession': lambda sensor: sensor,
            'createLogger': lambda *args: 'logger', 'getAuthenticatorIds': lambda sensor: {},
            '<init>': lambda *args: created.append(args), 'scheduleForSensor': lambda *args: submitted.append(args),
        })
        client, *args = created[0]
        self.assertEqual(args, ['context', 'finger', 10, 0, 'logger', 'bio', {}, callback])
        self.assertEqual(submitted, [(finger, 0, client)])
        single = f'scheduleClientMonitor(L{m.SENSORS}BaseClientMonitor;)V'
        double = f'scheduleClientMonitor(L{m.SENSORS}BaseClientMonitor;L{m.SENSORS}ClientMonitorCallback;)V'
        self.assertEqual(method(self.old[m.SCHEDULER], double), method(self.new[m.SCHEDULER], double))
        self.assertIn('->' + double, method(self.new[m.SCHEDULER], single))
        scheduler = {'mRecentOperations': [15] + [4] * 49}
        queued = []
        calls = {
            'instance-of': lambda obj, kind: obj is client and kind == f'L{m.SENSORS}InvalidationClient;',
            'hasInvalidateAnthenticatorIds': lambda _, history, code: code in history,
            'scheduleClientMonitor': lambda *args: queued.append(args),
        }
        run(method(self.old[m.SCHEDULER], single), dict(p0=scheduler, p1=client), calls)
        self.assertEqual(queued, [])
        for _ in range(2):
            run(method(self.new[m.SCHEDULER], single), dict(p0=scheduler, p1=client), calls)
        self.assertEqual(queued, [(scheduler, client, 0)] * 2)
