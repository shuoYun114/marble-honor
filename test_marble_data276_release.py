"""Offline checks on the finished DSU, independent of legacy trial images."""
import json
from pathlib import Path
import unittest
from unittest.mock import patch

from inspect_marble_version import identify
from marble_data276 import RC, SCRIPT
from marble_image import Image
from marble_panel_r63 import check_no_panel
from test_marble_freezer_commit import ControllerQueue
from test_marble_freezer_serial import decode, Queue
import marble_r64 as r64
import test_marble_r63_idle276 as idle
from r63_regression import FIXTURES, historical_version


class Release(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = Image(r64.BASE)
        cls.code, cls.catches = decode(cls.image.dump('system/framework/services.jar'), typed=True)

    def test_broadcast_extends_freeze_deadline(self):
        queue = Queue(self.code)
        queue.schedule(100)
        old = queue.dequeue()
        queue.extend(10000)
        queue.events.clear()
        queue.dispatch(old)
        self.assertEqual(queue.events, [])
        self.assertTrue(queue.record.pending)
        queue.dispatch(queue.dequeue())
        self.assertEqual([e for e in queue.events if e[0] == 'freeze'], [('freeze', 1, 10100)])

    def test_freeze_and_thaw(self):
        queue = ControllerQueue(self.code, self.catches)
        queue.freeze()
        self.assertTrue(queue.record.frozen and queue.binder)
        queue.thaw()
        self.assertFalse(queue.record.frozen or queue.binder or queue.optimizer.mFrozenProcesses)

    def test_screen_off_polling(self):
        worker = self.image.dump(SCRIPT)
        for state in (1, 3, 4):
            log = idle.Idle276().replay(worker, f'echo {state}')
            self.assertEqual(len(log), 110)
            self.assertEqual([e for e in log if e.startswith('sync:')],
                             [f'sync:{t}' for t in range(0, 300, 30)])

    def test_no_fixed_panel(self):
        check_no_panel(self.image)

    def test_wallet_and_editor_scopes(self):
        for name, scopes in (
            ('wallet-compat', ['android', 'com.xiaomi.account', 'com.miui.tsmclient', 'com.android.se']),
            ('gallery-compat', ['com.miui.gallery', 'com.miui.mediaeditor']),
        ):
            config = json.loads(self.image.dump(f'system/etc/marblehook/modules.d/{name}.json'))
            self.assertIs(config['enabled'], True)
            self.assertCountEqual(config['scopes'], scopes)
            self.assertEqual(config['dex'], f'/system/framework/marblehook/{name}.apk')
        self.assertEqual(self.image.dump('system/framework/marblehook/wallet-compat.apk'),
                         self.image.dump('system/app/WalletCompat/WalletCompat.apk'))

    def test_reject_mixed_workers(self):
        self.assertEqual(historical_version(), 'r63-marble-honor276')
        self.assertEqual(identify(r64.BASE), 'r63-marble-data276')
        dump = Image.dump
        for old_path in (RC, SCRIPT):
            def mixed(image, path, option='--cat'):
                if path == old_path:
                    return (FIXTURES/'data276'/Path(path).name).read_bytes()
                return dump(image, path, option)

            with self.subTest(path=old_path), patch.object(Image, 'dump', mixed):
                with self.assertRaisesRegex(ValueError, '修复版框架或钱包不匹配'):
                    identify(r64.BASE)
