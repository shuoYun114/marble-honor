"""检查 ANR 汇总不把并发、重复快照或已复用的 PID 误认成新故障。"""

from pathlib import Path
import unittest

from inspect_r46_anr import NEARBY, SECURITY, NFC, SCREEN_RECEIVER, inspect


SAMPLE = Path(__file__).parent / 'work/dsu/r45/live-sample/logcat-all.txt'
START = [f'ActivityManager: Start proc 20:{NEARBY}/u0a143',
         f'ActivityManager: Start proc 30:{SECURITY}/1000']
TX = ('AppEyeBinderBlock: parseBinderLogs, readLine: incoming transaction 17: 0000 '
      'from 20:22 to 30:31 code 1 flags 12 pri 0:120 r1 node 11 size 108:0 data 0000')
ANR = [f'ActivityManager: ANR in {NEARBY}', 'ActivityManager: PID: 20']


def replay(messages):
    return inspect(f'12-11 19:00:00.111  1234   77 I {msg}\r\n' for msg in messages)


class AnrTests(unittest.TestCase):
    def test_deduplicate(self):
        result = replay([*START, TX, TX, 'am_anr  : [0,20,com.hihonor.nearby]', *ANR])
        self.assertEqual(result['anr'], {NEARBY: 1})
        self.assertEqual(result['nearby_with_security_calls'], 1)
        calls = result['nearby'][0]['transactions']
        self.assertEqual(list(calls), ['17'])
        self.assertFalse(calls['17']['main_thread'])

    def test_multiple_threads_count_once_per_anr(self):
        main = TX.replace('transaction 17:', 'transaction 18:').replace('20:22', '20:20')
        reason = 'ActivityManager: Reason: Broadcast of Intent { act=android.intent.action.SCREEN_ON }'
        data = replay([*START, TX, main, *ANR, reason, *ANR])
        self.assertEqual(data['nearby_threads'], {'screen_on':{'main_observed':1}, 'missing':{'no_observation':1}})
        self.assertEqual(len(data['nearby'][0]['transactions']), 2)
        self.assertEqual(data['nearby'][0]['phase'],'screen_on')

    def test_screen_receiver_requires_exact_component(self):
        reason = 'ActivityManager: Reason: Broadcast of Intent { act=android.intent.action.SCREEN_OFF '
        for component, expected in [(f'cmp={SCREEN_RECEIVER}', 'hwddmp'),
                (f'cmp={SCREEN_RECEIVER}0', 'unconfirmed'), ('', 'unconfirmed'),
                (f'dat={SCREEN_RECEIVER}', 'unconfirmed'),
                (f'cmp=other/private cmp={SCREEN_RECEIVER}', 'unconfirmed'),
                ('} cmp=' + SCREEN_RECEIVER, 'unconfirmed')]:
            result = replay([*ANR, reason + component + ' }'])
            self.assertEqual(result['nearby'][0]['receiver'], expected)
            self.assertNotIn('private', str(result))

    def test_stale_or_unrelated(self):
        for events in ([TX], [*START, TX, START[0]], [*START, TX.replace('12 pri', '13 pri')],
                       [*START, 'ActivityManager: Start proc 30:other/1000', TX]):
            with self.subTest(events=events):
                self.assertEqual(replay([*events, *ANR])['nearby_with_security_calls'], 0)

    def test_phases_interleaved_and_unrelated(self):
        rows = [(1, ANR[0]), (2, f'ActivityManager: ANR in {SECURITY}'), (2,'ActivityManager: PID: 30'),
                (1,ANR[1]), (3,'ActivityManager: Reason: Broadcast of Intent { act=android.intent.action.SCREEN_ON }'),
                (2,'ActivityManager: Reason: Broadcast of Intent { act=android.intent.action.SCREEN_OFF dat=private }'),
                (1,'ActivityManager: Reason: executing service com.hihonor.nearby/com.hihonor.duallink.service.DualLinkService, private'),
                (1,'ActivityManager: Reason: private'), (2,ANR[0]), (2,ANR[1]), (2,ANR[0]), (2,ANR[1]),
                (2,'ActivityManager: Reason: Broadcast of Intent { act=android.intent.action.SCREEN_ON_OTHER }')]
        result = inspect(f'12-11 19:00:00.111  1234   {thread} I {msg}\n' for thread,msg in rows)
        self.assertEqual(result['phases'], {NEARBY:{'dual_link':1,'missing':1,'other':1}, SECURITY:{'screen_off':1}})
        self.assertNotIn('private', str(result))

    def test_malformed_log_and_partial_reason(self):
        result = replay([*START,TX.replace('flags 12','flags zz'),*ANR,
                         'ActivityManager: Reason: executing service com.hihonor.nearby/com.hihonor.devicemanager.service.CloudDeviceManagerServiceFake',
                         'ActivityManager: ANR in ', 'ActivityManager: PID: 20', ANR[0], 'ActivityManager: PID: private'])
        self.assertEqual(result['anr'], {NEARBY:1})
        self.assertEqual(result['phases'], {NEARBY:{'other':1}})
        self.assertEqual(result['nearby_with_security_calls'],0)

    @unittest.skipUnless(SAMPLE.is_file(), '需 r45 日志')
    def test_r45(self):
        with SAMPLE.open(encoding='utf-8', errors='replace') as lines:
            result = inspect(lines)
        self.assertEqual(result['anr'], {NEARBY: 17, SECURITY: 4, 'com.android.nfc': 12})
        self.assertEqual(result['phases'], {
            NFC:{'startup':12}, SECURITY:{'screen_off':4},
            NEARBY:{'cloud_device':8,'dual_link':4,'screen_off':3,'screen_on':2}})
        self.assertEqual([r['receiver'] for r in result['nearby'] if 'receiver' in r], ['hwddmp'] * 5)
        self.assertEqual(result['nearby_threads'], {
            'cloud_device':{'worker_only':8}, 'dual_link':{'worker_only':4},
            'screen_off':{'worker_only':2,'no_observation':1},
            'screen_on':{'worker_only':1,'main_observed':1}})
        # 第一条 ANR 前的启动记录已被环形缓冲覆盖。31293 有两笔不同线程的调用。
        expected = {
            28982: {'1106241'},
            29791: {'1131943', '1153285'},
            31628: {'1173817', '1174040', '1210768', '1246517', '1273714', '1302049', '1321659', '1337034'},
            8007: {'1354585', '1367291', '1397804', '1410479', '1424007', '1441401'},
        }
        self.assertEqual(result['nearby_with_security_calls'], 16)
        self.assertEqual({serial: tx['target_pid'] for row in result['nearby']
                          for serial, tx in row['transactions'].items()},
                         {serial: target for target, serials in expected.items() for serial in serials})
        calls = [tx for row in result['nearby'] for tx in row['transactions'].values()]
        self.assertEqual(len(calls), 17)
        self.assertEqual(sum(tx['main_thread'] for tx in calls), 1)
        self.assertEqual({(tx['code'], tx['size'], tx['offsets']) for tx in calls}, {('1', 108, 0)})
