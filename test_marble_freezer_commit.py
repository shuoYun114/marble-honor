"""在 r58 DEX 的冻结和解冻调用上模拟控制器提交前、提交后抛异常。"""
from hashlib import sha256
from io import BytesIO
from unittest import TestCase
from zipfile import ZipFile

from preflight_r58 import RELEASE, WORK
from stage_r50_system import read
from test_marble_freezer_serial import Queue, decode, FREEZE, THAW, QUICK, UNFREEZE
import marble_freezer_commit as patcher
from r47_sim import metadata
from stage_r58_system import MAGIC, MAGIC_PIN

IMAGE = WORK / (RELEASE + '-trial/system.img')
AOSP = 4


class ControllerQueue(Queue):
    def __init__(self, code, catches):
        super().__init__(code)
        self.catches = catches
        self.optimizer.mAm = self.ams
        self.optimizer.mFreezer = 'freezer'
        self.optimizer.mFrozenProcesses = {}
        self.binder_busy = 0
        self.binder = False
        self.mask = 0
        self.fault = None
        self.read_error = False

    def handler(self, key, pc):
        for lo, hi, kind, target in self.catches[key]:
            if lo <= pc < hi and kind in ('Ljava/lang/RuntimeException;', 'Ljava/lang/Exception;', '<any>'):
                return target

    def freeze(self):
        self.schedule(10)
        self.dispatch(self.dequeue())

    def thaw(self, quick=None):
        if quick is not None:
            self.run(QUICK, {7: self.optimizer, 8: self.app.pid, 9: quick})
        else:
            self.run(UNFREEZE, {1: self.optimizer, 2: self.app, 3: 7, 4: 0})
        assert not self.locks

    def invoke(self, name, args):
        if name == 'unfreezeAppInternalLSP':
            assert self.locks == ['freezer']
            return self.run(THAW, dict(enumerate(args, 12)))
        if name == 'freezeBinder':
            if args[2]:
                assert self.locks == [self.ams, 'proc']
            else:
                self.events.append(('release', args[1]))
                if self.release_error:
                    return self.release_error
            self.binder = bool(args[2])
            return 0
        if name in ('setProcessFrozen', 'setProcessUnfrozenForced', 'getProcessFreezeState'):
            assert args[:3] == [self.optimizer.mHnFrozenAppService, self.app.pid, self.app.uid]
            if name == 'getProcessFreezeState':
                self.events.append(('query', self.mask))
                if self.read_error:
                    raise RuntimeError('read')
                return self.mask
            assert '.AOSP:' in args[-1]
            self.events.append(('controller', name))
            if self.fault == 'before':
                raise RuntimeError('before compute')
            if name == 'setProcessUnfrozenForced':
                self.mask = 0
                result = 2
            elif args[3]:
                result = self.controller_result
                if result in (0, 1):
                    self.mask |= AOSP
            else:
                self.mask &= ~AOSP
                result = 4 if self.mask else 2
            if self.fault == 'after':
                raise RuntimeError('after compute')
            return result
        if name == '-$$Nest$fgetmFrozenProcesses': return self.optimizer.mFrozenProcesses
        if name == 'put': args[0][args[1]] = args[2]
        elif name == 'delete': args[0].pop(args[1])
        elif name == 'get': return args[0].get(args[1], 0)
        elif name == 'size': return len(args[0])
        elif name == 'isZramWrittenBack': return False
        elif name == 'setIsZramWrittenBack': pass
        elif name == 'min': return min(args[0], args[2])
        elif name == 'obtainMessage' and args[1] == 4: return 'unfreeze'
        elif name == 'sendMessage' and args[1] == 'unfreeze':
            self.events.append(('report',))
            return True
        elif name == 'dispatchUnfrozenEvent':
            assert not self.locks
            self.events.append(('event',))
        elif name == 'e': self.events.append(('error',))
        else: return super().invoke(name, args)


class CommitTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = read(IMAGE, patcher.PATH)
        cls.jar = patcher.patch(cls.source)
        cls.code, cls.catches = decode(cls.jar, typed=True)

    def queue(self):
        return ControllerQueue(self.code, self.catches)

    def test_freeze_failed_before_commit(self):
        q = self.queue()
        q.fault = 'before'
        q.freeze()
        self.assertFalse(q.binder, '控制器尚未提交，Binder 仍被暂停')
        self.assertEqual(q.events.count(('release', 1)), 1)
        self.assertEqual(q.events.count(('notify', 1)), 2)
        self.assertIn(('cancelled', 1), q.events)
        self.assertFalse(q.record.frozen or q.record.pending or q.optimizer.mFrozenProcesses)

    def test_freeze_failed_after_commit(self):
        q = self.queue()
        q.fault = 'after'
        q.freeze()
        self.assertTrue(q.record.frozen, '控制器已提交，系统没有登记冻结')
        self.assertTrue(q.binder)
        self.assertEqual(q.optimizer.mFrozenProcesses, {1: q.app})
        self.assertEqual(q.events.count(('frozen', 1)), 1)
        self.assertNotIn(('release', 1), q.events)
        q.fault = None
        q.thaw()
        self.assertFalse(q.mask or q.record.frozen or q.binder or q.optimizer.mFrozenProcesses)

    def test_thaw_failed_after_commit(self):
        q = self.queue()
        q.freeze()
        q.fault = 'after'
        q.thaw()
        self.assertFalse(q.record.frozen, '控制器已解冻，系统仍保留冻结记录')
        self.assertFalse(q.binder or q.mask or q.optimizer.mFrozenProcesses)
        self.assertEqual(q.events.count(('report',)), 1)
        self.assertEqual(q.events.count(('event',)), 1)

    def test_quick_failure_must_not_announce_thaw(self):
        for reason in (7, 1, 9):
            with self.subTest(reason=reason):
                q = self.queue()
                q.freeze()
                q.fault = 'before'
                q.thaw(reason)
                self.assertEqual(q.mask, AOSP)
                self.assertNotIn(('event',), q.events, '仍被冻结时发出了解冻通知')

    def test_success_requires_no_readback(self):
        for reason in (None, 7, 1, 9):
            with self.subTest(reason=reason):
                q = self.queue()
                q.freeze()
                q.thaw(reason)
                self.assertFalse(q.mask or q.binder)
                self.assertFalse(any(e[0] == 'query' for e in q.events))
                self.assertIn(('event',) if reason else ('report',), q.events)

    def test_independent_owners(self):
        for mask in (1, 2, 8, 11):
            for fault in ('before', 'after'):
                with self.subTest(mask=mask, fault=fault):
                    q = self.queue()
                    q.mask, q.fault = mask, fault
                    q.freeze()
                    self.assertEqual(q.record.frozen, fault == 'after')
                    self.assertEqual(q.mask, mask | (AOSP if fault == 'after' else 0))
                    if fault == 'after':
                        q.thaw()
                        self.assertEqual(q.mask, mask)
                        self.assertFalse(q.record.frozen)
                        self.assertIn(('report',), q.events)

    def test_no_double_release_when_pg_owns_binder(self):
        for held in (0, 1):
            q = self.queue()
            q.proxy, q.vendor_frozen, q.fault = 1, held, 'before'
            q.freeze()
            self.assertEqual(q.events.count(('release', 1)), 1 - held)
            self.assertFalse(q.record.frozen)
            self.assertIn(('cancelled', 1), q.events)

    def test_no_retry_on_rollback_failure(self):
        q = self.queue()
        q.fault, q.release_error = 'before', 1
        q.freeze()
        self.assertEqual(q.events.count(('release', 1)), 1)
        self.assertTrue(q.binder)
        self.assertFalse(q.record.frozen)
        self.assertIn(('warning',), q.events)
        self.assertNotIn(('frozen', 1), q.events)

    def test_failed_thaw_remains_tracked_until_retry(self):
        q = self.queue()
        q.freeze()
        q.fault = 'before'
        q.thaw()
        self.assertTrue(q.record.frozen)
        self.assertEqual(q.optimizer.mFrozenProcesses, {1: q.app})
        self.assertNotIn(('report',), q.events)
        q.fault = None
        q.thaw()
        self.assertFalse(q.record.frozen or q.optimizer.mFrozenProcesses)
        self.assertEqual(q.events.count(('report',)), 1)

    def test_quick_after_commit(self):
        for reason in (7, 1, 9):
            for mask in (0, 1):
                with self.subTest(reason=reason, mask=mask):
                    q = self.queue()
                    q.mask = mask
                    q.freeze()
                    q.fault = 'after'
                    q.thaw(reason)
                    self.assertEqual(q.mask, mask if reason == 7 else 0)
                    self.assertEqual(q.events.count(('event',)), int(q.mask == 0))
                    self.assertEqual(q.events.count(('query', q.mask)), 1)

    def test_readback_failure_never_reissues_or_announces_success(self):
        for action in ('freeze', None, 7, 1, 9):
            with self.subTest(action=action):
                q = self.queue()
                if action != 'freeze':
                    q.freeze()
                q.events.clear()
                q.read_error, q.fault = True, 'before'
                if action == 'freeze':
                    q.freeze()
                else:
                    q.thaw(action)
                events = [e[0] for e in q.events]
                self.assertEqual(events.count('controller'), 1)
                self.assertEqual(events.count('query'), 1)
                self.assertFalse(set(events) & {'event', 'report', 'frozen'})
                self.assertFalse(q.locks)

    def test_release_and_tree(self):
        self.assertEqual(sha256(read(IMAGE, MAGIC)).hexdigest(), MAGIC_PIN)
        tree = read(IMAGE, patcher.TREE)
        self.assertEqual(patcher.patch_tree(tree, self.source), metadata(self.jar))
        with ZipFile(BytesIO(self.source)) as src, ZipFile(BytesIO(self.jar)) as dst:
            self.assertIsNone(dst.testzip())
            self.assertEqual(src.namelist(), dst.namelist())
            self.assertEqual([name for name in src.namelist() if src.read(name) != dst.read(name)], ['classes.dex'])
            self.assertEqual(sha256(dst.read('classes.dex')).hexdigest(), patcher.DEX_TARGET)
        for data in (self.jar, self.source[:-1]):
            with self.assertRaises(ValueError):
                patcher.patch(data)
        with self.assertRaises(ValueError):
            patcher.patch_tree(tree[:-1], self.source)

    def test_only_controller_calls_change_exception_target(self):
        old, catches = decode(self.source, typed=True)
        def targets(table, pc):
            return [(kind, dest) for lo, hi, kind, dest in table if lo <= pc < hi]
        changed = []
        for key, body in old.items():
            for pc, op in body.items():
                self.assertEqual(self.code[key][pc], op)
                before = targets(catches[key], pc)
                after = targets(self.catches[key], pc)
                if before == after:
                    continue
                self.assertIn('IHnFrozenAppService;.setProcess', op)
                self.assertEqual(before[0][0], 'Ljava/lang/Exception;')
                self.assertEqual(before[0][0], after[0][0])
                self.assertEqual(before[1:], after[1:])
                self.assertTrue(self.code[key][after[0][1]].startswith('move-exception '))
                self.assertEqual(targets(self.catches[key], after[0][1])[1:], before[1:])
                changed.append(key)
        self.assertCountEqual(changed, [FREEZE, THAW, QUICK, QUICK])
