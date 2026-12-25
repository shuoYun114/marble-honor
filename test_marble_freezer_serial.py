"""按 r57 两版 DEX 的实际消息序号、分支和锁回放排期，内核及系统服务均为模拟。"""
from hashlib import sha256
from io import BytesIO
import operator
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest import TestCase
from zipfile import ZipFile

import marble_freezer_serial as patcher
from preflight_r57 import RELEASE, WORK
from r47_sim import metadata
from stage_r50_system import read

IMAGE = WORK / (RELEASE + '-trial/system.img')
OPT = 'CachedAppOptimizer'
HANDLER = OPT + '$FreezeHandler'
SCHEDULE = OPT + '.freezeAppAsyncInternalLSP'
HANDLE = HANDLER + '.handleMessage'
FREEZE = HANDLER + '.freezeProcess'
THAW = OPT + '.unfreezeAppInternalLSP'
TEMP = OPT + '.unfreezeTemporarily'
UPDATE = OPT + '.updateEarliestFreezableTime'
QUICK = OPT + '.unfreezeProcess'
UNFREEZE = OPT + '.unfreezeAppLSP'


def decode(data, *, typed=False):
    with ZipFile(BytesIO(data)) as jar, TemporaryDirectory() as tmp:
        path = Path(tmp) / 'classes.dex'
        path.write_bytes(jar.read(path.name))
        code, catches = {}, {}
        current = None
        with subprocess.Popen(['dexdump','-d',path],stdout=subprocess.PIPE) as proc:
            for raw in proc.stdout:
                if b'|[' in raw and (m := re.match(rb'^[a-f0-9]+: +\|\[[a-f0-9]+\] com.android.server.am.([^:]+):(.*)',raw)):
                    current = m[1].decode(errors='replace')
                    if (current not in (SCHEDULE,HANDLE,FREEZE,THAW,TEMP,UPDATE,QUICK,UNFREEZE)
                            or (current == TEMP and b';IJ)' not in m[2])
                            or (current == UNFREEZE and b';IZ)' not in m[2])):
                        current = None
                        continue
                    assert current not in code
                    code[current], catches[current] = {}, []
                elif current and b'|[' in raw and re.match(rb'^[a-f0-9]+: +\|\[',raw):
                    current = None
                elif current:
                    line = raw.decode(errors='replace').strip()
                    if '|' in line:
                        addr, op = line.split('|',1)[1].split(': ',1)
                        # dexdump 把解冻时长上限 0x7fffffff 显示为浮点 NaN。
                        if op.startswith('const-wide/32 ') and op.endswith('// #7fffffff'):
                            op = op.split('#')[0] + '#int 2147483647'
                        code[current][int(addr,16)] = op.split(' //')[0]
                    elif m := re.fullmatch(r'0x(\w+) - 0x(\w+)',line):
                        bounds = tuple(int(x,16) for x in m.groups())
                    elif m := re.fullmatch(r'(\S+) -> 0x(\w+)',line):
                        if typed:
                            catches[current].append((*bounds,m[1],int(m[2],16)))
                        elif m[1]=='<any>':
                            catches[current].append((*bounds,int(m[2],16)))
        assert proc.returncode==0 and len(code)==8
    return code,catches


def process(pid):
    record = SimpleNamespace(pending=False, frozen=False, sticky=False, override=False,
                             marbleFreezeSerial=0, earliest=0, delay=None)
    return SimpleNamespace(pid=pid, uid=10000+pid, info=0, mOptRecord=record, mHnProcessRecordEx='iaware', processName='sample')


class Queue:
    def __init__(self, code):
        self.code = code
        self.app = process(1)
        self.record = self.app.mOptRecord
        self.optimizer = SimpleNamespace(mUseFreezer=True, mFreezeHandler=self, mProcLock='proc', mFreezerLock='freezer')
        self.ams = SimpleNamespace(mHwAMSEx='oem',mProcessStateController='state')
        self.optimizer.mHnFrozenAppService = 1
        self.proxy = self.vendor_frozen = self.release_error = 0
        self.binder_busy, self.controller_result = 1, 0
        setattr(self,'this$0',self.optimizer)
        self.now, self.queue, self.events = 0, [], []
        self.accept, self.suspended, self.disabled = True, False, False
        self.interrupt = self.early = None
        self.locks = []

    def schedule(self, delay, app=None, force=False):
        self.run(SCHEDULE, {8:self.optimizer,9:app or self.app,10:delay,11:0,12:force})

    def extend(self, delay):
        self.run(TEMP, {2:self.optimizer,3:self.app,4:7,5:delay,6:0})

    def cancel(self):
        self.run(THAW,{12:self.optimizer,13:self.app,14:7,15:0})

    def dequeue(self):
        self.queue.sort(key=lambda m:m.due)
        msg = self.queue.pop(0)
        self.now = max(msg.due,self.now)
        return msg

    def dispatch(self, msg):
        self.run(HANDLE,{10:self,11:msg})
        assert not self.locks

    def invoke(self, name, args):
        if name == 'isPendingFreeze': return args[0].pending
        if name == 'setPendingFreeze': args[0].pending = bool(args[1])
        elif name == 'isFrozen': return args[0].frozen
        elif name == 'isFreezeSticky': return args[0].sticky
        elif name == 'setFreezerOverride': args[0].override = bool(args[1])
        elif name == 'getEarliestFreezableTime': return args[0].earliest
        elif name == 'setEarliestFreezableTime': args[0].earliest = args[1]
        elif name == 'setLastUsedTimeout': args[0].delay = args[1]
        elif name == 'getSetAdj': return 800
        elif name in ('getCurAdj','getUidRecord','getFrozenByIAware','pgShouldNotFreeze'): return 0
        elif name == 'getPid': return args[0].pid
        elif name == 'uptimeMillis': return self.now
        elif name == 'max': return max(args[0],args[2])
        elif name == 'obtainMessage':
            assert args[0] is self and args[1:3]==[3,1]
            return SimpleNamespace(what=args[1],arg1=args[2],arg2=args[3],obj=args[4])
        elif name in ('sendMessage','sendMessageDelayed'):
            assert args[0] is self
            if self.accept:
                args[1].due = self.now+(args[2] if name=='sendMessageDelayed' else 0)
                self.queue.append(args[1])
                if self.early is not None:
                    self.early(self.dequeue())
            return int(self.accept)
        elif name == 'removeMessages':
            if args[1]==7: return
            assert args[0] is self and args[1]==3
            self.queue = [m for m in self.queue if m.obj is not args[2]]
        elif name in ('reportProcessFreezableChangedLocked','-$$Nest$mreportProcessFreezableChangedLocked'):
            assert args[0] is self.optimizer
            self.events.append(('notify',args[1].pid))
        elif name == 'updateEarliestFreezableTime': return self.run(UPDATE,dict(enumerate(args,4)))
        elif name == 'unfreezeAppLSP': self.run(THAW,{12:args[0],13:args[1],14:args[2],15:0})
        elif name == 'freezeAppAsyncLSP': self.schedule(args[2],args[1])
        elif name == '-$$Nest$fgetmAm': return self.ams
        elif name == '-$$Nest$fgetmProcLock': return 'proc'
        elif name == '-$$Nest$fgetmFreezerOverride': return self.suspended
        elif name == '-$$Nest$fgetmPGProxyBinderEnable': return self.proxy
        elif name == 'isFrozenByHAware': return self.vendor_frozen
        elif name == '-$$Nest$fgetmFreezer': return 'freezer'
        elif name == 'killCachedAppInSingleAppModeLocked':
            self.events.append(('single',args[1].pid))
            return 0
        elif name == 'freezeProcess':
            if self.interrupt:
                hook, self.interrupt = self.interrupt, None
                hook()
            return self.run(FREEZE,dict(enumerate(args,17)))
        elif name == 'freezeBinder':
            assert self.locks == [self.ams,'proc']
            if args[2]:
                self.events.append(('freeze',args[1],self.now))
                return self.binder_busy
            self.events.append(('release',args[1]))
            return self.release_error
        elif name == 'getFreezeUnfreezeTime': return 0
        elif name == 'setProcessFrozen':
            assert args[1:4]==[1,10001,1]
            self.events.append(('controller',self.controller_result))
            return self.controller_result
        elif name == 'setFrozen': args[0].frozen = bool(args[1])
        elif name == 'getBinderFreezeInfo': return 0
        elif name == 'onProcessFrozen': self.events.append(('frozen',args[1].pid))
        elif name == 'w': self.events.append(('warning',))
        elif name in ('setFreezeUnfreezeTime','-$$Nest$smtraceAppFreeze','setHasCollectedFrozenPSS',
                      '-$$Nest$fgetmFrozenProcesses','put','size','setFrozenProcessCount','instant','beginProto',
                      'beginNested','addField','endNested','endProto','emit','valueOf','writeEvent','write',
                      'dispatchFrozenEvent','sendEmptyMessageDelayed'): return 0
        elif name == 'handleBinderFreezerFailure': self.events.append(('busy',args[1].pid))
        elif name == 'onProcessFrozenCancelled': self.events.append(('cancelled',args[1].pid))
        elif name not in ('<init>','append','toString','d','i') and not name.startswith(('trace','boostPriority','resetPriority')):
            raise AssertionError((name,args))

    def handler(self, key, pc):
        if key == SCHEDULE:
            target, = [h for lo,hi,h in self.catches if lo<=pc<hi]
            return target

    def run(self, key, regs):
        body = self.code[key]
        following = dict(zip(body,list(body)[1:]))
        pc, depth = 0, len(self.locks)
        for _ in range(400):
            current, text = pc, body[pc]
            pc = following.get(pc)
            op, _, arg = text.partition(' ')
            r = [int(n) for n in re.findall(r'\bv(\d+)\b',arg)]
            if op.startswith('return'):
                assert depth==len(self.locks)
                return regs[r[0]] if r else None
            if op in ('nop','check-cast'): continue
            if op.startswith('const-string') or op=='new-instance': regs[r[0]] = arg
            elif op.startswith('const-wide') and '#double' in arg: regs[r[0]] = 0
            elif op.startswith('const'): regs[r[0]] = int(arg.split('#int ')[1])
            elif op=='sget-object': regs[r[0]] = arg
            elif op in ('int-to-long', 'long-to-int'): regs[r[0]] = regs[r[1]]
            elif op=='filled-new-array': result = [regs[n] for n in r]
            elif op=='xor-int/lit8': regs[r[0]] = regs[r[1]] ^ int(arg.split('#int ')[1])
            elif op=='and-int/lit8': regs[r[0]] = regs[r[1]] & int(arg.split('#int ')[1])
            elif op=='move-exception': regs[r[0]] = exception
            elif op=='throw': raise regs[r[0]]
            elif op.startswith('move-result'): regs[r[0]] = result
            elif op.startswith('move'): regs[r[0]] = regs[r[1]]
            elif op.startswith('iget'): regs[r[0]] = getattr(regs[r[1]],arg.split(';.')[1].split(':')[0])
            elif op.startswith('iput'): setattr(regs[r[1]],arg.split(';.')[1].split(':')[0],regs[r[0]])
            elif op == 'sget-boolean': regs[r[0]] = self.disabled if 'sDisableFreeze:' in arg else False
            elif op == 'monitor-enter': self.locks.append(regs[r[0]])
            elif op == 'monitor-exit': assert self.locks.pop()==regs[r[0]]
            elif op.startswith('invoke-'):
                try:
                    result = self.invoke(arg.split(';.')[1].split(':')[0],[regs.get(n) for n in r])
                except RuntimeError as err:
                    pc = self.handler(key,current)
                    if pc is None: raise
                    exception = err
            elif op == 'add-int/lit8':
                value = regs[r[1]]+int(arg.split('#int ')[1])
                regs[r[0]] = (value+2**31)%2**32-2**31
            elif op == 'cmp-long': regs[r[0]] = regs[r[1]]-regs[r[2]]
            elif op == 'add-long/2addr': regs[r[0]] += regs[r[1]]
            elif op == 'sub-long/2addr': regs[r[0]] -= regs[r[1]]
            elif op.startswith('goto'): pc = int(arg,16)
            elif op.startswith('if-'):
                a = regs[r[0]]
                b = 0 if op.endswith('z') else regs[r[1]]
                if getattr(operator, op[3:].rstrip('z'))(a, b):
                    pc = int(arg.rsplit(' ',1)[1],16)
            else: raise AssertionError((key,text))
        raise AssertionError('回放未结束')


def remove_check(code,method):
    body = code[method].copy()
    field, = [pc for pc,op in body.items() if 'marbleFreezeSerial:' in op]
    pc = next(pc for pc,op in body.items() if pc>field and op.startswith('if-ne '))
    body[pc] = 'nop'
    return code | {method:body}


class FreezeTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = read(IMAGE,patcher.PATH)
        cls.jar = patcher.patch(cls.source)
        cls.old,_ = decode(cls.source)
        cls.new,cls.catches = decode(cls.jar)

    def test_artifacts(self):
        tree = read(IMAGE,patcher.TREE)
        self.assertEqual(patcher.patch_tree(tree,self.source),metadata(self.jar))
        with ZipFile(BytesIO(self.source)) as a, ZipFile(BytesIO(self.jar)) as b:
            self.assertEqual(a.namelist(),b.namelist())
            self.assertEqual([n for n in a.namelist() if a.read(n)!=b.read(n)],['classes.dex'])
            self.assertEqual(sha256(b.read('classes.dex')).hexdigest(),patcher.DEX_TARGET)
        for data in (self.jar,self.source[:-1]):
            with self.assertRaises(ValueError): patcher.patch(data)
        with self.assertRaises(ValueError): patcher.patch_tree(tree[:-1],self.source)
        for method in (THAW,TEMP,UPDATE): self.assertEqual(self.old[method],self.new[method])

    def test_dequeued_before_broadcast(self):
        for code,stale in [(self.old,True),(self.new,False),(remove_check(self.new,HANDLE),True)]:
            q = Queue(code)
            q.schedule(100)
            previous = q.dequeue()
            q.extend(10000)
            self.assertEqual(q.record.earliest,10100)
            q.events.clear()
            q.dispatch(previous)
            self.assertEqual(('single',1) in q.events,stale)
            self.assertEqual(q.record.pending,code is not self.old)
            if code is self.new: self.assertEqual(q.events,[])
            q.dispatch(q.dequeue())
            self.assertEqual([e for e in q.events if e[0]=='freeze'],[('freeze',1,100 if code is self.old else 10100)])
            self.assertFalse(q.record.pending)

    def test_replaced_before_process_lock(self):
        for code in (self.old,self.new,remove_check(self.new,FREEZE)):
            q = Queue(code)
            q.schedule(5)
            q.interrupt = lambda:q.extend(5000)
            q.dispatch(q.dequeue())
            self.assertEqual(q.record.pending,code is self.new)
            if code is self.new: self.assertNotIn(('cancelled',1),q.events)
            q.dispatch(q.dequeue())
            self.assertEqual([e for e in q.events if e[0]=='freeze'],[('freeze',1,5005 if code is self.new else 5)])

    def test_immediate_dequeue_before_sender_returns(self):
        # 持进程锁排期时，处理器可完成 AMS 初检，但真正消费仍要等进程锁。
        for code in (self.old,self.new):
            q = Queue(code)
            observed = []
            def early(msg):
                observed.append((msg, q.record.pending, msg.arg2==q.record.marbleFreezeSerial))
            q.early = early
            q.schedule(0)
            (msg, pending, matches), = observed
            self.assertTrue(matches)
            self.assertEqual(pending,code is self.new)
            if pending: q.dispatch(msg)
            self.assertEqual(q.record.pending,code is self.old)
            self.assertEqual(q.queue,[])
            self.assertEqual(('freeze',1,0) in q.events,code is self.new)

    def test_post_rejected_and_retry(self):
        for code in (self.old,self.new):
            for replace in (False,True):
                q = Queue(code)
                if replace: q.schedule(40)
                q.events.clear()
                q.accept = False
                q.schedule(0 if replace else 30)
                self.assertEqual(q.queue,[])
                self.assertEqual(q.record.pending,code is self.old)
                if code is self.new: self.assertEqual(q.events,[('notify',1)])
                q.accept = True
                q.schedule(800)
                self.assertEqual(len(q.queue),int(code is self.new))

    def test_rollback_on_send_exception(self):
        body = self.new[SCHEDULE]
        for replace in (False,True):
            q = Queue(self.new)
            if replace: q.schedule(4)
            q.catches = self.catches[SCHEDULE]
            failure = RuntimeError('queue')
            def fail(msg):
                raise failure
            q.early = fail
            with self.assertRaises(RuntimeError) as error:
                q.schedule(0 if replace else 4)
            self.assertIs(error.exception,failure)
            self.assertFalse(q.record.pending)
            self.assertFalse(q.queue)
        self.assertEqual(len(self.catches[SCHEDULE]),2)
        for lo,hi,handler in self.catches[SCHEDULE]:
            self.assertEqual(hi-lo,3)
            self.assertIn(';.sendMessage',body[lo])
            self.assertTrue(body[handler].startswith('move-exception '))

    def test_same_process_immediate_replacement(self):
        q = Queue(self.new)
        q.record.marbleFreezeSerial = 2**31-2
        q.schedule(12)
        previous = q.dequeue()
        q.schedule(0)
        q.dispatch(previous)
        self.assertEqual(q.record.marbleFreezeSerial,-2**31)
        self.assertTrue(q.record.pending)
        self.assertEqual(q.events,[('notify',1)])
        q.dispatch(q.dequeue())
        self.assertIn(('freeze',1,12),q.events)

    def test_cancel_without_new_request(self):
        for during in (False,True):
            histories = []
            for code in (self.old,self.new):
                q = Queue(code)
                q.schedule(5)
                previous = q.dequeue()
                if during: q.interrupt = q.cancel
                else: q.cancel()
                q.dispatch(previous)
                self.assertFalse(q.record.pending)
                self.assertEqual(('cancelled',1) in q.events,during)
                histories.append(q.events)
            self.assertEqual(*histories)

    def test_other_process_and_repeated_extension(self):
        q = Queue(self.new)
        other = process(2)
        q.schedule(1)
        q.schedule(2,other)
        prev = q.dequeue()
        for delay in (10,200,40,50,5): q.extend(delay)
        q.dispatch(prev)
        q.dispatch(q.dequeue())
        self.assertTrue(q.record.pending)
        q.dispatch(q.dequeue())
        self.assertEqual([e for e in q.events if e[0]=='freeze'],[('freeze',2,2),('freeze',1,201)])
        self.assertEqual(q.queue,[])

    def test_controller_returns_failure(self):
        for code in (self.old,self.new):
            for result in (0,1,8,None):
                with self.subTest(result=result,patched=code is self.new):
                    q = Queue(code)
                    q.binder_busy = 0
                    q.controller_result = result
                    if result is None: q.optimizer.mHnFrozenAppService = 0
                    q.schedule(3)
                    q.dispatch(q.dequeue())
                    rejected = code is self.new and result in (8,None)
                    self.assertFalse(q.record.pending)
                    self.assertEqual(q.record.frozen,not rejected)
                    self.assertEqual(('frozen',1) in q.events,not rejected)
                    self.assertEqual(('cancelled',1) in q.events,rejected)
                    self.assertEqual(q.events.count(('release',1)),int(rejected))
                    self.assertEqual(q.events.count(('notify',1)),1+int(rejected))

    def test_no_second_release_when_binder_owned_by_vendor(self):
        for vendor_frozen in (0,1):
            q = Queue(self.new)
            q.proxy, q.vendor_frozen, q.binder_busy = 1,vendor_frozen,0
            q.controller_result = 8
            q.schedule(3)
            q.dispatch(q.dequeue())
            self.assertEqual(q.events.count(('release',1)),1-vendor_frozen)
            self.assertFalse(q.record.frozen)
            self.assertIn(('cancelled',1),q.events)

    def test_release_failure_does_not_report_success(self):
        q = Queue(self.new)
        q.binder_busy,q.controller_result,q.release_error = 0,8,1
        q.schedule(3)
        q.dispatch(q.dequeue())
        self.assertIn(('warning',),q.events)
        self.assertFalse(q.record.frozen)
        self.assertNotIn(('frozen',1),q.events)

    def test_existing_pauses_and_policy(self):
        for code in (self.old,self.new):
            q = Queue(code)
            q.disabled = True
            q.schedule(12)
            q.disabled = False
            q.record.sticky = True
            q.schedule(12)
            self.assertEqual(q.queue,[])
            q.schedule(30,force=True)
            q.schedule(14)
            self.assertEqual([m.due for m in q.queue],[30])
            q.suspended = True
            q.dispatch(q.dequeue())
            self.assertTrue(q.record.override)
            self.assertFalse(q.record.pending)
            self.assertIn(('cancelled',1),q.events)
            self.assertNotIn(('freeze',1,30),q.events)

    def test_lock_exits_and_catches(self):
        for key in (HANDLE,FREEZE):
            body = self.new[key]
            check, = [pc for pc,op in body.items() if 'marbleFreezeSerial:' in op]
            handler, = [target for start,end,target in self.catches[key] if start<=check<end]
            self.assertTrue(body[handler].startswith('move-exception'))
            self.assertEqual(sum('monitor-enter' in op for op in body.values()),
                             sum('monitor-enter' in op for op in self.old[key].values()))
        self.assertEqual(sum(op.startswith('return ') for op in self.new[FREEZE].values()),8)
        self.assertEqual(sum(';.freezeProcess:' in op for op in self.new[HANDLE].values()),1)
