from io import BytesIO
import shutil
import subprocess
import unittest
from zipfile import ZipFile

from prepare_dsu_r18 import WORK
import r49_sim_retry as retry
from test_r47_sim import methods

IMAGE = WORK / 'r48-blur-trial/system.img'


def callback(ops, error, marker=0):
    # 只执行 ICCID 回调中控制重试的分支，返回本次是否会再发起请求及新请求标记。
    code = {int(line[:4], 16): line.split(': ', 1)[1].split(' //')[0] for line in ops}
    pc = 0x1676
    regs = {}
    new_marker = 0
    for _ in range(64):
        op = code[pc]
        fields = op.replace(',', '').split()
        if '.exception:' in op:
            regs[fields[1]] = error
        elif op.startswith('instance-of'):
            regs[fields[1]] = int(regs[fields[2]] in ('unsupported', 'radio'))
        elif op.startswith('check-cast') and 'CommandException;' in op and error == 'file':
            return 'bad cast', None
        elif op.startswith('iget ') and '.arg1:' in op:
            regs[fields[1]] = marker
        elif op.startswith(('const/4 ', 'const/16 ')):
            regs[fields[1]] = int(fields[-1])
        elif op.startswith('move-result-object') and 'getCommandError:' in code[pc - 3]:
            regs[fields[1]] = error
        elif 'REQUEST_NOT_SUPPORTED:' in op:
            regs[fields[1]] = 'unsupported'
        elif 'obtainMessage:(III)' in op:
            args = op.split('{')[1].split('}')[0].split(', ')
            new_marker = regs[args[2]]
        elif 'loadEFTransparent:' in op:
            return 'retry', new_marker
        elif 'notifyRegisterLoadIccID:' in op:
            return 'error', None
        elif 'bcdIccidToString:' in op:
            return 'success', None
        if (op.startswith('goto') or (op.startswith('if-eqz ') and not regs[fields[1]])
                or (op.startswith('if-nez ') and regs[fields[1]])
                or (op.startswith('if-ne ') and regs[fields[1]] != regs[fields[2]])):
            pc = int(op.split()[-1], 16)
        else:
            pc = min(addr for addr in code if addr > pc)
    raise AssertionError('未到达 ICCID 回调出口')


@unittest.skipUnless(IMAGE.is_file() and shutil.which('dexdump'), '需 r48 和 DEX 工具')
class RetryTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.jar = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + retry.SIM, IMAGE])
        cls.result = retry.patch(cls.jar)
        cls.ops = methods(cls.result)['SIMRecords.handleMessage:']

    def test_second_unsupported_is_terminal(self):
        status, token = callback(self.ops, 'unsupported')
        self.assertEqual(status, 'retry')
        self.assertEqual(callback(self.ops, 'unsupported', token), ('error', None))

    def test_real_file_error_without_cast(self):
        self.assertEqual(callback(self.ops, 'file'), ('error', None))

    def test_success_or_other_radio_error(self):
        for token in (0, 1):
            self.assertEqual(callback(self.ops, None, token), ('success', None))
            self.assertEqual(callback(self.ops, 'radio', token), ('error', None))

    def test_finish_and_counter(self):
        code = {op[:4]: op for op in self.ops}
        for addr, token in [('1676', 'const/16 v16, #int 1 '), ('1678', 'iget v4, v0, Landroid/os/Message;.arg1:'),
                            ('1694', 'const/4 v2, #int 4 '), ('1695', 'const/4 v3, #int 1 '),
                            ('1697', 'invoke-virtual {v1, v2, v3, v4}'), ('169c', '#int 12258 '),
                            ('169e', 'loadEFTransparent:'), ('16a1', 'goto 16bc'), ('16bc', 'mRecordsToLoad:'),
                            ('16be', 'add-int/lit8 v0, v0, #int 1 '), ('16c0', 'iput v0, v1'),
                            ('16c2', 'goto 171c'), ('16b6', 'goto 1711'), ('1719', 'notifyRegisterLoadIccID:'),
                            ('171c', 'goto 174a'), ('174a', 'onRecordLoaded:')]:
            self.assertIn(token, code[addr])

    def test_exact_scope_and_tree(self):
        with ZipFile(BytesIO(self.jar)) as old, ZipFile(BytesIO(self.result)) as new:
            self.assertEqual(old.namelist(), new.namelist())
            self.assertEqual([p for p in old.namelist() if old.read(p) != new.read(p)], ['classes.dex'])
            before, after = old.read('classes.dex'), bytearray(new.read('classes.dex'))
            for offset, size in ((8, 24), (0x30cde0, 88), (0x30ce5c, 30)):
                after[offset:offset + size] = before[offset:offset + size]
            self.assertEqual(before, bytes(after))
        tree = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + retry.SIM + retry.META, IMAGE])
        self.assertEqual(retry.metadata(self.jar), tree)
        self.assertEqual(retry.metadata(self.result), retry.patch_meta(tree))
        for func, bad in [(retry.patch, self.jar[:-1]), (retry.patch, self.result),
                          (retry.patch_meta, tree[:-1]), (retry.patch_meta, retry.metadata(self.result))]:
            with self.assertRaises(ValueError):
                func(bad)
