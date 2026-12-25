"""在 r53 触控补丁后的真实 DEX 上重放消息，Settings 和消息队列只用内存桩。"""
from hashlib import sha1, sha256
from io import BytesIO
import math
from pathlib import Path
import re
import struct
import subprocess
from tempfile import TemporaryDirectory
from concurrent.futures import ThreadPoolExecutor
from threading import Event, Lock, RLock
from unittest import TestCase
from unittest.mock import patch
from zipfile import ZipFile
import zlib

import marble_brightness_owner as owner
import marble_touch_guard as guard
from stage_r50_system import WORK, read


FLOAT = 'screen_auto_brightness_float'
INT = 'screen_auto_brightness'


def disassemble(jar):
    methods = {}
    target = re.compile(rb'\] com\.android\.server\.(?:lights\.(?:HwLightsService(?:\$HnBrightnessHandler)?|'
                        rb'MarbleBrightnessOwner)|policy\.(?:MarbleTouch|EasyWakeUpManager))\.')
    with TemporaryDirectory() as tmp, ZipFile(BytesIO(jar)) as z:
        dex = Path(tmp) / 'classes.dex'
        dex.write_bytes(z.read('classes.dex'))
        with subprocess.Popen(['dexdump', '-d', dex], stdout=subprocess.PIPE) as proc:
            body = None
            for raw in proc.stdout:
                if b'|[' in raw:
                    body = None
                    if target.search(raw):
                        name = raw.split(b'] ', 1)[1].decode().split('.')[-1].strip()
                        body = methods[name] = {}
                elif body is not None and b'|' in raw:
                    pc, _, code = raw.split(b'|', 1)[1].decode().partition(': ')
                    body[pc] = code.split(' //')[0].strip()
            if proc.wait():
                raise AssertionError('dexdump')
    return methods


class Replay:
    """只解释这些 DEX 方法用到的指令，未知调用直接失败。"""
    def __init__(self, code, optimize=False):
        self.code = code
        self.s = dict(mAutoBrightnessEnabled=1, mWriteAutoBrightnessDbEnable=1,
                      mLcdBrightness=0, mUpdateBrightnessHandler=1, mIsHighPrecision=0,
                      mHwNormalizedBrightnessMapping=1, mIncreaseMinBrightnessEnable=0,
                      mBrightnessDbMsgOptimize=optimize, mIsDefaultDisplayBrightness=1,
                      mContentResolver=1, mBrightnessSliderPresence=0,
                      mInAutoBrightnessDimmingScene=0, mBrightnessFloatLastFrame=0)
        self.queue = []
        self.writes = []
        self.after_float = None
        self.before_conversion = None
        self.monitors = {}
        self.contended = Event()
        self.rear = False
        self.threshold = -1
        self.ratio = 1.0
        self.scenes = []
        self.s.update(mNeedBrightnessMappingEnable=0, mDisplayEngineManager=1)
        # 执行服务构造函数初始化 mCurrentUserId 到下一字段之间的代码。
        ctor = code['<init>:(Landroid/content/Context;)V']
        start, stop = [next(pc for pc, op in ctor.items() if field in op)
                       for field in ('.mCurrentUserId:I', '.mIsDefaultDisplayBrightness:Z')]
        self.execute({k: v for k, v in ctor.items() if start <= k < stop}, {'v6': self.s, 'v0': 0})

    def invoke(self, method, *args):
        instructions = self.code[method]
        count = max(int(n) for op in instructions.values() for n in re.findall(r'\bv(\d+)\b', op)) + 1
        self.execute(instructions, {f'v{i}': a for i, a in enumerate(args, count - len(args))})

    def switch(self, user):
        self.invoke('updateCurrentUserId:(I)V', self.s, user)

    def send(self, brightness, default=1):
        self.s['mLcdBrightness'] = brightness
        self.invoke('sendUpdateaAutoBrightnessDbMsg:(Z)V', self.s, default)

    def reenable(self):
        self.s['mWriteAutoBrightnessDbEnable'] = 1
        self.invoke('sendUpdateaAutoBrightnessDbMsg:()V', self.s)

    def dim(self, enable):
        self.invoke('hwNotifyAutoBrightnessDbMsgStatus:(Z)V', self.s, enable)

    def drain(self):
        while self.queue:
            self.invoke('handleMessage:(Landroid/os/Message;)V', {'this$0': self.s}, self.queue.pop(0))

    def execute(self, code, r):
        pcs = list(code)
        ip = 0
        while ip < len(pcs):
            inst = code[pcs[ip]]
            ip += 1
            op, _, args = inst.partition(' ')
            a = args.split(', ')
            dst = a[0]
            if op == 'return-void':
                return
            if op in ('nop', 'check-cast'):
                continue
            if op == 'monitor-enter':
                lock = self.monitors.setdefault(id(r[dst]), RLock())
                if not lock.acquire(False):
                    self.contended.set()
                    if not lock.acquire(timeout=3): raise AssertionError('采样锁未释放')
                continue
            if op == 'monitor-exit':
                self.monitors[id(r[dst])].release()
                continue
            if op.startswith('const-string'):
                r[dst] = a[1].strip('"')
            elif op == 'const/high16':
                r[dst] = struct.unpack('f', struct.pack('i', int(a[1].split()[1])))[0]
            elif op in ('const/4', 'const/16'):
                r[dst] = int(a[1].split()[1])
            elif op == 'new-instance' and a[1].endswith('/MarbleBrightnessOwner;'):
                r[dst] = dict(hasFrame=0, mInAutoBrightnessDimmingScene=0, sample=0)
            elif op.startswith(('iget', 'iput')):
                field = a[2].split(';.')[1].split(':')[0]
                obj = r[a[1]]
                if op.startswith('iget'):
                    r[dst] = obj[field]
                else:
                    obj[field] = r[dst]
            elif op == 'sget-boolean' and '.DEBUG:' in args:
                r[dst] = 0
            elif op.startswith('goto'):
                ip = pcs.index(dst)
            elif op.startswith('if-'):
                x, y = r[dst], 0 if len(a) == 2 else r[a[1]]
                same = x is y if isinstance(x, dict) else x == y
                if {'eq': lambda: same, 'ne': lambda: not same,
                    'lt': lambda: x < y, 'gt': lambda: x > y}[op[3:].strip('z')]():
                    ip = pcs.index(a[-1])
            elif op.startswith('move-result'):
                r[dst] = result
            elif op in ('move', 'int-to-float'):
                r[dst] = r[a[1]]
            elif op == 'shl-int/lit8':
                r[dst] = r[a[1]] << int(a[2].split()[1])
            elif op == 'or-int/2addr':
                r[dst] |= r[a[1]]
            elif op == 'xor-int/2addr':
                r[dst] ^= r[a[1]]
            elif op == 'add-int/lit8':
                r[dst] = r[a[1]] + int(a[2].split()[1])
            elif op == 'sub-float/2addr':
                r[dst] -= r[a[1]]
            elif op == 'add-float/2addr':
                r[dst] += r[a[1]]
            elif op == 'div-float/2addr':
                r[dst] /= r[a[1]]
            elif op == 'float-to-double':
                r[dst] = r[a[1]]
                r['v' + str(int(dst[1:]) + 1)] = None  # DEX 宽寄存器的高位
            elif op == 'double-to-float':
                r[dst] = struct.unpack('f', struct.pack('f', r[a[1]]))[0]
            elif op == 'mul-float/2addr':
                r[dst] *= r[a[1]]
            elif op in ('cmpl-float', 'cmpg-float'):
                r[dst] = (r[a[1]] > r[a[2]]) - (r[a[1]] < r[a[2]])
            elif op.startswith('invoke-'):
                call = args.split(';.')[1].split(':')[0]
                vals = [r[v] for v in re.findall(r'v\d+', args.split('}')[0])]
                if call == '<init>' and 'MarbleBrightnessOwner;' in args:
                    self.invoke('<init>:(I)V', *vals)
                elif call == '<init>' and 'Ljava/lang/Object;' in args:
                    continue
                else:
                    result = self.call(call, vals)
            else:
                raise AssertionError(inst)

    def call(self, name, args):
        if name == 'handleMessage':
            return
        if name in ('hasMessages', 'removeMessages'):
            matches = [m for m in self.queue if m['what'] == args[1]
                       and (len(args) == 2 or m['obj'] is args[2])]
            if name == 'removeMessages':
                for msg in matches:
                    self.queue = [m for m in self.queue if m is not msg]
            return bool(matches)
        if name == 'obtainMessage':
            if len(args) == 3:
                return dict(what=args[1], obj=args[2])
            return dict(zip(('what', 'arg1', 'arg2', 'obj'), args[1:]))
        if name == 'sendToTarget':
            self.queue.append(args[0])
            return
        if name == 'sendEmptyMessage':
            self.queue.append(dict(what=args[-1]))
            return
        if name == 'valueOf':
            return (args[0],)
        if name == 'floatValue':
            return args[0][0]
        if name == 'floatToRawIntBits':
            return struct.unpack('i', struct.pack('f', args[0]))[0]
        if name == 'intBitsToFloat':
            return struct.unpack('f', struct.pack('i', args[0]))[0]
        if name == 'sendUpdateaAutoBrightnessDbMsg':
            self.invoke('sendUpdateaAutoBrightnessDbMsg:(Z)V', *args)
            return
        if name == 'setScene':
            self.scenes.append(tuple(args[1:]))
            return 0
        if name == 'hasRearSubScreen':
            return self.rear
        if name.startswith('-$$Nest$fget'):
            return args[0][name[12:]]
        if name.startswith('-$$Nest$fput'):
            args[0][name[12:]] = args[1]
            return
        if name == '-$$Nest$sfgetDEBUG':
            return 0
        if name == '-$$Nest$mbrightnessFloat10000ToFloat':
            if self.before_conversion:
                self.before_conversion()
            return args[1] / 10000
        if name == 'brightnessFloatToFloat255':
            return min(1, args[0]) * 255
        if name == 'brightnessFloat255ToFloat':
            return min(1, args[0] / 255)
        if name == 'darkLightLevelMaxThreshold':
            return self.threshold
        if name == 'darkLightLevelRatio':
            return self.ratio
        if name == 'pow':
            return math.pow(args[0], args[2])
        if name == 'round':
            return math.floor(args[0] + .5)
        if name in ('putFloatForUser', 'putIntForUser'):
            self.writes.append(tuple(args[1:]))
            if name == 'putFloatForUser' and self.after_float:
                self.after_float()
            return 1
        raise AssertionError(name)


class BrightnessOwnerTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.raw = read(WORK / 'r53-stability-trial/system.img', guard.PATH)
        cls.original = guard.patch(cls.raw)
        cls.result = owner.patch(cls.original)
        cls.code = disassemble(cls.result)

    def test_switch_after_enqueue(self):
        for optimized in (False, True):
            for users in ((10,), (10, 0)):
                with self.subTest(optimized=optimized, users=users):
                    replay = Replay(self.code, optimized)
                    replay.send(3200)
                    self.assertEqual(len(replay.queue), 1)
                    for user in users:
                        replay.switch(user)
                    replay.drain()
                    self.assertEqual(replay.writes, [])

    def test_switch_between_float_and_int(self):
        replay = Replay(self.code)
        replay.send(3200)
        replay.after_float = lambda: replay.switch(10)
        replay.drain()
        self.assertEqual(replay.writes, [(FLOAT, .32, 0), (INT, 82, 0)])

    def test_switch_around_animation_end(self):
        for before in (True, False):
            with self.subTest(before=before):
                replay = Replay(self.code, True)
                replay.dim(1)
                replay.send(3200)
                replay.drain()
                self.assertEqual(replay.writes, [])
                if before:
                    replay.switch(10)
                replay.dim(0)
                if not before:
                    replay.switch(10)
                replay.drain()
                self.assertEqual(replay.writes, [])

    def test_same_user(self):
        for optimized in (False, True):
            replay = Replay(self.code, optimized)
            replay.switch(10)
            replay.send(3200)
            replay.send(4200)
            replay.switch(10)
            replay.drain()
            expected = [(FLOAT, .42, 10)]
            if not optimized:
                expected.append((INT, 107, 10))
            self.assertEqual(replay.writes, expected)

    def test_in_flight_message_and_cache(self):
        for optimized in (False, True):
            replay = Replay(self.code, optimized)
            replay.send(3200)
            replay.before_conversion = lambda: replay.switch(10)
            replay.drain()
            expected = [(FLOAT, .32, 0)]
            if not optimized:
                expected.append((INT, 82, 0))
            self.assertEqual(replay.writes, expected)
            if optimized:
                replay.dim(0)
                replay.drain()
                self.assertEqual(replay.writes, expected)

    def test_dequeued_before_switch_and_return(self):
        for end in (False, True):
            replay = Replay(self.code, True)
            replay.dim(1)
            replay.send(3200)
            if end:
                replay.drain()
                replay.dim(0)
            pending = replay.queue.pop()
            replay.switch(10)
            replay.switch(0)
            replay.queue.append(pending)
            replay.drain()
            replay.dim(0)
            replay.drain()
            self.assertEqual(replay.writes, [])

    def test_reenable_does_not_import_previous_user_sample(self):
        replay = Replay(self.code)
        replay.s['mWriteAutoBrightnessDbEnable'] = 0
        replay.send(3200)
        self.assertEqual(replay.queue, [])
        replay.switch(10)
        replay.reenable()
        replay.drain()
        self.assertEqual(replay.writes, [])
        replay.s['mWriteAutoBrightnessDbEnable'] = 0
        replay.send(4200)
        replay.reenable()
        replay.drain()
        self.assertEqual(replay.writes, [(FLOAT, .42, 10), (INT, 107, 10)])

    def test_new_sample_during_replay(self):
        # 恢复线程读取旧采样后，第二条线程拿到新亮度。只有同一归属可以互斥。
        for locked in (False, True):
            code = dict(self.code)
            if not locked:
                for name, body in self.code.items():
                    if name.startswith('sendUpdateaAutoBrightnessDbMsg:'):
                        code[name] = {pc: 'nop' if op.startswith('monitor-') else op for pc, op in body.items()}
            replay = Replay(code)
            replay.s['mWriteAutoBrightnessDbEnable'] = 0
            replay.send(3200)
            original = replay.call
            entered, proceed = Event(), Event()
            once = Lock()

            def pause(name, args):
                if name == 'removeMessages' and once.acquire(False):
                    entered.set()
                    if not proceed.wait(3): raise AssertionError('恢复线程没有被唤醒')
                return original(name, args)

            replay.call = pause
            with ThreadPoolExecutor(max_workers=2) as pool:
                slow = pool.submit(replay.reenable)
                try:
                    self.assertTrue(entered.wait(3))
                    frame = pool.submit(replay.send, 4200)
                    if locked:
                        self.assertTrue(replay.contended.wait(2))
                    else:
                        frame.result(timeout=2)
                finally:
                    proceed.set()
                slow.result(timeout=3)
                frame.result(timeout=3)
            replay.drain()
            result = (.42, 107) if locked else (.32, 82)
            self.assertEqual(replay.writes, [(FLOAT, result[0], 0), (INT, result[1], 0)])

    def test_dim_and_slider(self):
        replay = Replay(self.code, True)
        replay.dim(1)
        replay.send(3200)
        replay.drain()
        self.assertEqual(replay.writes, [])
        replay.switch(0)
        replay.dim(0)
        replay.dim(0)
        replay.drain()
        self.assertEqual(replay.writes, [(FLOAT, .32, 0)])
        replay.s['mBrightnessSliderPresence'] = 1
        replay.dim(1)
        replay.send(4200)
        replay.drain()
        self.assertEqual(replay.writes[-1], (FLOAT, .42, 0))
        replay.s['mBrightnessSliderPresence'] = 0
        replay.switch(10)
        replay.send(5400)
        replay.drain()
        self.assertEqual(replay.writes[-1], (FLOAT, .54, 10))

    def test_other_displays_and_scene_messages(self):
        for rear in (False, True):
            replay = Replay(self.code, True)
            replay.rear = rear
            replay.s['mIsDefaultDisplayBrightness'] = 0
            replay.send(3200, default=0)
            replay.dim(0)
            replay.drain()
            self.assertEqual(replay.writes, [] if rear else [(FLOAT, .32, 0)] * 2)
            replay.queue.append(dict(what=1, arg1=32, arg2=419))
            replay.send(5400)
            replay.dim(0)
            replay.switch(10)
            self.assertEqual([msg['what'] for msg in replay.queue], [1])
            replay.drain()
            self.assertEqual(replay.scenes, [(26, ((1 if rear else 32) << 16) | 419)])

    def test_low_light_and_high_precision(self):
        for level in (.02, .027, .045, .45572832, .4752436, .8, 1.0):
            replay = Replay(self.code)
            replay.send(level * 10000)
            replay.drain()
            self.assertAlmostEqual(replay.writes[0][1], level)
        # r53 未开启反向暗光修正。另用合成面板参数触发原厂 pow 分支。
        replay = Replay(self.code)
        replay.threshold, replay.ratio = 13, 2.0
        replay.send(5 * 10000 / 255)
        replay.drain()
        self.assertEqual(replay.writes, [(FLOAT, 7 / 255, 0), (INT, 7, 0)])
        handler = '\n'.join(self.code['handleMessage:(Landroid/os/Message;)V'].values())
        self.assertRegex(handler, r'(?s)mIsHighPrecision:Z\nconst/high16 .*?\nnop\nnop\ninvoke-static .*?brightnessFloat10000ToFloat:')
        for method in ('darkLightLevelMaxThreshold', 'darkLightLevelRatio', 'Math;.pow:', 'brightnessFloat255ToFloat'):
            self.assertIn(method, handler)

    def test_touch_guard_still_active(self):
        run = '\n'.join(self.code['run:()V'].values())
        self.assertEqual(run.count('ActivityManager;.getCurrentUser:'), 2)
        self.assertIn('MarbleTouch;.schedule:', run)
        self.assertIn('MarbleTouch;.apply:', '\n'.join(self.code['setGestureValue:(Ljava/lang/String;I)V'].values()))
        self.assertIn('enforceCallingPermission', '\n'.join(self.code['setEasyWakeUpFlag:(I)Z'].values()))

    def test_real_jar_and_pins(self):
        self.assertEqual(sha256(self.original).hexdigest(), owner.SOURCE)
        self.assertEqual(sha256(self.result).hexdigest(), owner.TARGET)
        with ZipFile(BytesIO(self.original)) as old, ZipFile(BytesIO(self.result)) as new:
            self.assertIsNone(new.testzip())
            self.assertEqual(old.namelist(), new.namelist())
            self.assertEqual([p for p in old.namelist() if old.read(p) != new.read(p)], ['classes.dex'])
            dex = new.read('classes.dex')
            self.assertEqual(sha256(dex).hexdigest(), owner.DEX_TARGET)
            self.assertEqual(dex[12:32], sha1(dex[32:]).digest())
            self.assertEqual(dex[8:12], struct.pack('<I', zlib.adler32(dex[12:])))
        for invalid in (self.raw, self.original[:-1], self.result):
            with self.assertRaises(ValueError):
                owner.patch(invalid)
        with patch.object(owner, 'TARGET', '0' * 64), self.assertRaises(ValueError):
            owner.patch(self.original)
        with patch.dict(owner.PINS, {owner.HERE / 'OwnerPatch.java': '0' * 64}), self.assertRaises(ValueError):
            owner.patch(self.original)
