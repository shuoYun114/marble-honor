"""取真实 services.jar 和 services-magic.jar 的指令，交错执行采样与切换用户。"""
from concurrent.futures import ThreadPoolExecutor
from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from threading import Event
from unittest import TestCase
from zipfile import ZipFile

import marble_light_queue as queue
from preflight_display import IMAGE, patch_magic, read, light
from test_marble_brightness_owner import Replay, disassemble, FLOAT, INT


QUEUE_CLASS = object()


def methods(jar):
    wanted = re.compile(rb'\] com\.android\.server\.lights\.(?:MarbleLightQueue|LightsService\$LightImpl)\.(submit|enable|switchUser|updateUserId|writeAutoBrightnessDbEnable|setBrightness|hnMapIntoRealBacklightLevelSdr|hnMapIntoRealBacklightLevel):')
    result = {}
    with TemporaryDirectory() as tmp, ZipFile(BytesIO(jar)) as z:
        dex = Path(tmp) / 'classes2.dex'
        dex.write_bytes(z.read('classes2.dex'))
        with subprocess.Popen(['dexdump', '-d', dex], stdout=subprocess.PIPE) as proc:
            body = None
            for raw in proc.stdout:
                if b'|[' in raw:
                    body = None
                    match = wanted.search(raw)
                    if match and b'setBrightness:(F)V' not in raw:
                        body = result[match[1].decode()] = {}
                elif body is not None and b'|' in raw:
                    pc, _, op = raw.split(b'|', 1)[1].decode().partition(': ')
                    body[pc] = op.split(' //')[0].strip()
            if proc.wait(): raise AssertionError('无法回读采样指令')
    return result


class Sample(Replay):
    def __init__(self, magic, light):
        super().__init__(magic | light)
        self.arrived, self.resume = Event(), Event()
        self.hold_frame = False

    def execute(self, code, r):
        if code.get('0000', '').startswith('const-class v0, Lcom/android/server/lights/MarbleLightQueue;'):
            r['v0'] = QUEUE_CLASS
            code = {pc: op for pc, op in code.items() if pc != '0000'}
        return super().execute(code, r)

    def call(self, name, args):
        if name in ('submit', 'switchUser', 'enable'):
            return self.invoke(name, *args)
        if name == 'updateCurrentUserId': return self.switch(args[1])
        if name == 'sendUpdateaAutoBrightnessDbMsg':
            if self.hold_frame:
                self.hold_frame = False
                self.arrived.set()
                if not self.resume.wait(4): raise AssertionError('等待切换超时')
            signature = 'Z' if len(args) == 2 else ''
            return self.invoke(f'{name}:({signature})V', *args)
        return super().call(name, args)

    def submit(self, name, value):
        # 三个调用点的面板判断和换算之后，驱动代码之前。
        start, service, bright, flag = {
            'hnMapIntoRealBacklightLevel': (0x19, 5, 0, 4),
            'hnMapIntoRealBacklightLevelSdr': (0x19, 4, 2, 3),
            'setBrightness': (0x80, 14, 12, 2),
        }[name]
        code = self.code[name]
        body = {pc: op for pc, op in code.items() if start <= int(pc, 16) < start + 5}
        if 'submit:' in next(iter(body.values())): body = dict([next(iter(body.items()))])
        self.execute(body, {f'v{service}': self.s, f'v{bright}': value, f'v{flag}': 1})


class QueueTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = read(IMAGE, queue.PATH)
        cls.result = queue.patch(cls.original)
        cls.magic = disassemble(patch_magic(read(IMAGE, light.PATH)))
        cls.old = methods(cls.original)
        cls.new = methods(cls.result)

    def test_submit_races_switch(self):
        for path in ('hnMapIntoRealBacklightLevel', 'hnMapIntoRealBacklightLevelSdr', 'setBrightness'):
            for code in (self.old, self.new):
                with self.subTest(path=path, patched=code is self.new):
                    replay = Sample(self.magic, code)
                    replay.hold_frame = True
                    with ThreadPoolExecutor(max_workers=2) as workers:
                        submit = workers.submit(replay.submit, path, 3200)
                        try:
                            self.assertTrue(replay.arrived.wait(2))
                            switch = workers.submit(replay.invoke, 'updateUserId', {'this$0': replay.s}, 10)
                            if code is self.new:
                                self.assertTrue(replay.contended.wait(2))
                            else:
                                switch.result(timeout=2)
                        finally:
                            replay.resume.set()
                        submit.result(timeout=2)
                        switch.result(timeout=2)
                    replay.drain()
                    self.assertEqual(replay.writes, [] if code is self.new else [(FLOAT, .32, 10), (INT, 82, 10)])
                    replay.submit(path, 4200)
                    replay.drain()
                    self.assertEqual(replay.writes[-2:], [(FLOAT, .42, 10), (INT, 107, 10)])

    def test_disabled_then_replay(self):
        for switch in (False, True):
            replay = Sample(self.magic, self.new)
            outer = {'this$0': replay.s}
            replay.invoke('writeAutoBrightnessDbEnable', outer, 0)
            replay.submit('hnMapIntoRealBacklightLevel', 3200)
            self.assertFalse(replay.queue)
            if switch: replay.invoke('updateUserId', outer, 10)
            replay.invoke('writeAutoBrightnessDbEnable', outer, 1)
            replay.drain()
            self.assertEqual(replay.writes, [] if switch else [(FLOAT, .32, 0), (INT, 82, 0)])

    def test_jar_tree_and_methods(self):
        with ZipFile(BytesIO(self.original)) as old, ZipFile(BytesIO(self.result)) as new:
            self.assertIsNone(new.testzip())
            self.assertEqual(old.namelist(), new.namelist())
            self.assertEqual([p for p in old.namelist() if old.read(p) != new.read(p)], ['classes2.dex'])
            self.assertEqual(sha256(new.read('classes2.dex')).hexdigest(), queue.DEX_TARGET)
        tree = read(IMAGE, queue.TREE)
        self.assertEqual(queue.patch_tree(tree, self.original), queue.metadata(self.result))
        with self.assertRaises(ValueError): queue.patch_tree(tree, self.result)
        for data in (self.result, self.original[:-1]):
            with self.assertRaises(ValueError): queue.patch(data)
        self.assertEqual(set(self.new)-set(self.old), {'submit', 'switchUser', 'enable'})
        for name in ('submit', 'switchUser', 'enable'):
            ops = list(self.new[name].values())
            self.assertEqual(ops[1], 'monitor-enter v0')
            self.assertEqual(ops[-5:], ['monitor-exit v0', 'return-void', 'move-exception v1', 'monitor-exit v0', 'throw v1'])
            self.assertFalse(any('Settings' in op for op in ops))
