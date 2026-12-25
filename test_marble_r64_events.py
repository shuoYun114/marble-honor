"""Replay boot and SIM events using the exact worker extracted from the r65 ZIP."""
from marble_image import Image
import test_marble_data276_events as events
import marble_r65 as r64
from marble_data276 import INIT, DATA, SCRIPT, RC
from hashlib import sha256


class R64Events(events.DataEvents):
    @classmethod
    def setUpClass(cls):
        image = Image(r64.OUT / r64.NAME)
        cls.worker = image.dump(SCRIPT).decode()
        cls.rc = image.dump(RC)

    def test_service_and_triggers(self):
        self.assertIn(INIT, self.rc)
        self.assertEqual(self.rc.count(b'service marble_data_restore '), 1)
        self.assertEqual(self.rc.count(b'    start marble_data_restore'), 2)
        self.assertTrue(self.worker.split('\n', 1)[1].startswith(DATA.decode()))
        self.assertEqual(sha256(self.worker.encode()).hexdigest(), r64.PINS[SCRIPT])
        self.assertEqual(sha256(self.rc).hexdigest(), r64.PINS[RC])
        self.assertEqual(self.worker.count('service call isub 31 i32'), 1)
