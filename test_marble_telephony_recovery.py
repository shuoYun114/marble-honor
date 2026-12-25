"""使用 r56 与候选 DEX 的实际分支、异常表和虚构数据回放启动及读卡路径。"""
from hashlib import sha256
from io import BytesIO
from itertools import product
from pathlib import Path
import re
import struct
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import marble_telephony_recovery as phone
from preflight_r56 import WORK, RELEASE
from stage_r50_system import read

IMAGE = WORK / (RELEASE + '-trial/system.img')
ICC = ('SimResponse.responseIccIo', 'RadioResponse.responseIccIo')
BIND = 'ImsResolver.bindCarrierServicesIfAvailable'
PARSE = 'ImsResolver.marbleParseOverrides'
RESTORE = 'ImsResolver.marbleRestoreDefault'
READ = 'ImsResolver.getImsPackageOverrideConfig'
BASE = 'ImsResolver.carrierConfigChanged'
ALL = (*ICC, BIND, PARSE, RESTORE, READ, BASE, 'RIL.processResponseDoneInternal',
       'RIL.processResponseCleanUp', 'SIMRecords.handleMessage', 'CommandException.fromRilErrno',
       'ImsResolver.initializeInternal', 'IccIoResult.success')


def methods(jar):
    with ZipFile(BytesIO(jar)) as z, TemporaryDirectory() as tmp:
        dex = z.read('classes.dex')
        path = Path(tmp)/'classes.dex'
        path.write_bytes(dex)
        code, catches, offsets = {}, {}, {}
        current = None
        with subprocess.Popen(['dexdump','-d',path],stdout=subprocess.PIPE) as proc:
            for raw in proc.stdout:
                if b'|[' in raw and (heading := re.match(rb'^[a-f0-9]+: +\|\[([a-f0-9]+)\] (.*)', raw)):
                    pc, signature = heading.groups()
                    key = signature.split(b':',1)[0].decode(errors='replace').rsplit('.',2)
                    current = '.'.join(key[-2:])
                    if current not in ALL:
                        current = None
                        continue
                    assert current not in code, current
                    offsets[current] = int(pc,16)
                    code[current] = {}
                    catches[current] = []
                elif current:
                    line = raw.decode(errors='replace').strip()
                    if '|' in line:
                        addr, op = line.split('|',1)[1].split(': ',1)
                        code[current][int(addr,16)] = op.split(' //')[0]
                    elif match := re.fullmatch(r'0x(\w+) - 0x(\w+)',line):
                        lo, hi = (int(x,16) for x in match.groups())
                    elif match := re.fullmatch('Ljava/lang/RuntimeException; -> 0x(\\w+)',line):
                        catches[current].append((lo,hi,int(match[1],16)))
        assert proc.returncode==0
    return code,catches,dex,offsets


class Replay:
    def __init__(self, extracted, subs=(11,22)):
        self.code, self.catches, _, _ = extracted
        self.subs = list(subs)
        self.reverse = {value:i for i,value in enumerate(subs)}
        self.fresh = list(subs)
        self.config = {key: {'applied':True} for key in subs}
        self.fields = dict(mNumSlots=len(subs),mCarrierConfigReceived=0,mSubscriptionManagerProxy='slots',
                           mTelephonyManagerProxy='phone',mCarrierConfigManager='config',mContext='context',
                           mEventLog='log',mRil='ril')
        self.current = [-1]*len(subs)
        self.states = [5]*len(subs)
        self.lookups, self.queries, self.changes, self.overrides = [], [], [], []
        self.services = {}
        self.fail = None
        self.sim_result = dict(sw1=144,sw2=0,simResponse='AB')
        self.request = {'mResult':'handler'}
        self.sent, self.done = [], []

    def invoke(self, name, args, caller):
        if self.fail == name: raise RuntimeError('临时不可用')
        if name == 'getConfigForSubId':
            self.lookups.append(args[1]); return self.config.get(args[1])
        if name == 'getImsPackageOverrideConfig': return self.run(READ,2,args)
        if name == 'marbleParseOverrides': return self.run(PARSE,3,args)
        if name == 'marbleRestoreDefault': return self.run(RESTORE,3,args)
        if name == 'getString': return args[0].get(args[1],args[2])
        if name == 'getOrDefault': return args[0].get(args[1],args[2])
        if name == 'valueOf': return args[0]
        if name == 'isEmpty': return not args[0]
        if name == 'put': args[0][args[1]] = args[2]; return
        if name == 'isUsableSubscriptionId': return 0 <= args[0] < 0x7fffffff
        if name == 'isConfigForIdentifiedCarrier': return bool(args[0] and args[0].get('applied'))
        if name == 'getSimState':
            assert args[:2]==['phone','context']; return self.states[args[2]]
        if name == 'getSlotIndex': return self.reverse.get(args[1],-1)
        if name == 'getSubId':
            if args[0]=='slots': return (self.fresh if caller==RESTORE else self.subs)[args[1]]
            assert args[0] is self.fields
            return self.current[args[1]]
        if name == 'setSubId':
            assert args[0] is self.fields
            self.current[args[1]] = args[2]; return
        if name == 'setCarrierConfiguredPackageName': self.overrides.append(args[1:]); return
        if name == 'getVisibleImsServiceInfoFromCache': return self.services.get(args[1])
        if name == 'scheduleQueryForFeatures': self.queries.append(args[1]); return
        if name in ('updateBoundDeviceServices','calculateFeatureConfigurationChange','updateBoundServices'):
            self.changes.append(name); return
        if name == 'processResponse': return self.request
        if name == 'sendMessageResponse': self.sent.append(args[1]); return
        if name == 'processResponseDone':
            assert args[0]=='ril' and args[1] is self.request
            self.done.append((args[2]['error'],args[3])); return
        if name == '<init>' and caller in ICC:
            result, sw1, sw2, data = args
            if isinstance(data,str):
                if len(data)%2 or not re.fullmatch('[A-Fa-f0-9]*',data): raise RuntimeError('无效读卡数据')
                data=bytes.fromhex(data)
            result.update(sw1=sw1, sw2=sw2, payload=data); return
        if name in ('<init>','d','log','append','toString'): return args[0]
        raise AssertionError(name)

    def run(self, caller=BIND, base=13, args=None):
        body = self.code[caller]
        regs = dict(enumerate(args if args is not None else [self.fields],base))
        following = dict(zip(body,list(body)[1:]))
        pc=0
        for _ in range(1024):
            op,_,arg=body[pc].partition(' ')
            r=[int(x) for x in re.findall(r'\bv(\d+)\b',arg)]
            next_pc=following.get(pc)
            try:
                if op.startswith('invoke-'):
                    value=self.invoke(arg.split(';.')[1].split(':')[0],[regs[i] for i in r],caller)
                elif op.startswith('move-result'): regs[r[0]]=value
                elif op in ('move','move-object'): regs[r[0]]=regs[r[1]]
                elif op in ('const/4','const/16'): regs[r[0]]=int(arg.split()[-1])
                elif op.startswith('const-string'): regs[r[0]]=arg.split('"')[1]
                elif op=='new-instance': regs[r[0]]={}
                elif op=='new-array':
                    assert arg.endswith('[B'); regs[r[0]]=bytes(regs[r[1]])
                elif op=='sget-object':
                    assert 'EMPTY_MAP' in arg or 'FEATURE_LOG_MAP' in arg
                    regs[r[0]]={}
                elif op.startswith('iget'):
                    if regs[r[1]] is None: raise RuntimeError('无结果对象')
                    regs[r[0]]=regs[r[1]][arg.split(';.')[1].split(':')[0]]
                elif op.startswith('iput'): regs[r[1]][arg.split(';.')[1].split(':')[0]]=regs[r[0]]
                elif op=='add-int/lit8': regs[r[0]]=regs[r[1]]+int(arg.split()[-1])
                elif op.startswith('goto'): next_pc=int(arg,16)
                elif op=='if-ge':
                    if regs[r[0]]>=regs[r[1]]: next_pc=int(arg.split()[-1],16)
                elif op=='if-gt':
                    if regs[r[0]]>regs[r[1]]: next_pc=int(arg.split()[-1],16)
                elif op in ('if-eq','if-ne','if-eqz','if-nez'):
                    a=regs[r[0]]
                    equal=(a is None or a==0) if op.endswith('z') else a==regs[r[1]]
                    if equal==op.startswith('if-eq'): next_pc=int(arg.split()[-1],16)
                elif op=='return-void': return
                elif op=='return-object': return regs[r[0]]
                elif op!='check-cast': raise AssertionError(body[pc])
            except RuntimeError:
                targets=[t for lo,hi,t in self.catches[caller] if lo<=pc<hi]
                if not targets: raise
                next_pc,=targets
            pc=next_pc
        raise AssertionError('启动遍历未结束')

    def respond(self, method, error):
        self.run(method,4,[self.fields,{'error':error},self.sim_result])


class RecoveryTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.original = read(IMAGE,phone.PATH)
        cls.candidate = phone.patch(cls.original)
        cls.old, cls.new = map(methods,(cls.original,cls.candidate))

    def test_startup_broadcast_before_and_after(self):
        for extracted in (self.old,self.new):
            sim=Replay(extracted); sim.run()
            self.assertEqual(sim.current, [-1,-1] if extracted is self.old else [11,22])
            self.assertEqual(sim.lookups,[11,22])
            self.assertEqual(sim.changes.count('calculateFeatureConfigurationChange'),int(extracted is self.new))
            # 后续正常广播有权修正映射，包括移除卡。
            sim.run(BASE,2,[sim.fields,0,33]); sim.run(BASE,2,[sim.fields,1,-1]); self.assertEqual(sim.current,[33,-1])

    def test_avoid_wrong_or_incomplete_subscription(self):
        for slot, issue in product((0,1),('unknown','missing','unapplied','absent','locked','disabled','swapped','replaced','mapped','sentinel')):
            with self.subTest(slot=slot,issue=issue):
                s=Replay(self.new); sub=s.subs[slot]; peer=1-slot
                if issue=='unknown': s.subs[slot]=-1
                if issue=='sentinel': s.subs[slot]=0x7fffffff
                if issue=='missing': s.config[sub]=None
                if issue=='unapplied': s.config[sub]['applied']=False
                if issue in ('absent','locked','disabled'): s.states[slot]={'absent':1,'locked':2,'disabled':6}[issue]
                if issue=='swapped': s.reverse[sub]=peer
                if issue=='replaced': s.fresh[slot]=44
                if issue=='mapped': s.current[slot]=77
                s.states[peer]=10
                s.run(); self.assertEqual(s.current[peer],s.subs[peer])
                self.assertEqual(s.current[slot],77 if issue=='mapped' else -1)

    def test_failed_probe(self):
        for error in ('getSlotIndex','getSimState','isConfigForIdentifiedCarrier'):
            s=Replay(self.new);s.fail=error;s.run()
            self.assertEqual(s.current,[-1,-1]);self.assertEqual(s.changes,[])
            self.assertFalse(s.fields['mCarrierConfigReceived'])

    def test_overrides_and_pending_dynamic_query(self):
        for slot,kind,metadata in product((0,1),('', 'mmtel_', 'rcs_'),(False,True)):
            with self.subTest(slot=slot,kind=kind,metadata=metadata):
                a,b=Replay(self.old),Replay(self.new)
                for s in (a,b):
                    s.services['custom']={'featureFromMetadata':metadata}
                    s.config[s.subs[slot]]['config_ims_'+kind+'package_override_string']='custom'
                    s.run()
                self.assertEqual(a.overrides,b.overrides);self.assertEqual(a.queries,b.queries)
                self.assertEqual(b.current,[11,22])
                self.assertEqual(a.current[1-slot],-1)
                for s in (a,b): self.assertEqual(s.changes.count('calculateFeatureConfigurationChange'),int(metadata))

    def test_normal_radio_and_unmatched(self):
        for method,code,error,data in product(ICC,(self.old,self.new),(0,2),(None,'','A02f')):
            sim=Replay(code); sim.sim_result['simResponse']=data;sim.respond(method,error)
            expected=dict(sw1=144,sw2=0,payload=None if data is None else bytes.fromhex(data))
            self.assertEqual(sim.sent,[] if error else [expected]);self.assertEqual(sim.done,[(error,expected)])
            sim=Replay(code);sim.request=None;sim.respond(method,error)
            self.assertFalse(sim.sent or sim.done)

    def test_malformed_result_is_completed_once(self):
        for method,error,data in product(ICC,(0,2,6),('a','ABC','0z',None)):
            for code in (self.old,self.new):
                sim=Replay(code)
                if data is None: sim.sim_result=None
                else: sim.sim_result['simResponse']=data
                if code is self.old:
                    with self.assertRaises(RuntimeError): sim.respond(method,error)
                    self.assertFalse(sim.done)
                else:
                    sim.respond(method,error)
                    self.assertEqual(sim.done,[(error or 66,dict(sw1=0x6f,sw2=0,payload=b''))])
                self.assertFalse(sim.sent)

    def test_callback_failure_is_not_replayed(self):
        for method,error in product(ICC, ('sendMessageResponse','processResponseDone')):
            sim=Replay(self.new);sim.fail=error
            with self.assertRaises(RuntimeError):sim.respond(method,0)
            self.assertFalse(sim.done)

    def test_original_paths_and_error_code(self):
        old,_,_,_=self.old
        code,catches,dex,addresses=self.new
        for method in (READ,BASE,'ImsResolver.initializeInternal','RIL.processResponseDoneInternal',
                       'RIL.processResponseCleanUp','SIMRecords.handleMessage','IccIoResult.success'):
            self.assertEqual(old[method],code[method])
        for method,d in zip(ICC,(1,0)):
            self.assertEqual({pc:code[method][pc] for pc in old[method]},old[method])
            self.assertEqual(catches[method],[(10+d,19+d,34+d)])
        self.assertIn('getException:',code['SIMRecords.handleMessage'][0x9d6])
        self.assertIn('onError:',code['RIL.processResponseDoneInternal'][0x70])
        self.assertIn('processResponseCleanUp:',code['RIL.processResponseDoneInternal'][0x73])
        self.assertIn('release:',code['RIL.processResponseCleanUp'][7])
        key='CommandException.fromRilErrno'
        pc=3
        offset=addresses[key]+16+2*int(code[key][pc].split()[-1],16)
        typ,size,first=struct.unpack_from('<HHi',dex,offset)
        self.assertEqual(typ,0x100);self.assertTrue(first<=66<first+size)
        target=pc+struct.unpack_from('<i',dex,offset+8+4*(66-first))[0]
        self.assertIn('INVALID_RESPONSE',code[key][target+2])

    def test_jar_tree_and_source_pins(self):
        tree=read(IMAGE,phone.TREE)
        updated=phone.patch_tree(tree,self.original)
        self.assertEqual(updated,phone.metadata(self.candidate))
        self.assertEqual(sha256(updated).hexdigest(),phone.TREE_TARGET)
        with ZipFile(BytesIO(self.original)) as a, ZipFile(BytesIO(self.candidate)) as b:
            self.assertEqual(a.namelist(),b.namelist());self.assertIsNone(b.testzip())
            self.assertEqual([k for k in a.namelist() if a.read(k)!=b.read(k)],['classes.dex'])
        with self.assertRaises(ValueError):phone.patch(self.candidate)
        with self.assertRaises(ValueError):phone.patch_tree(updated,self.original)
        with self.assertRaises(ValueError):phone.patch_tree(tree,self.candidate)
