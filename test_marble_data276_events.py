"""Replay independent SIM events using the released worker and local shell stubs."""
import subprocess
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

import marble_data276 as data
import marble_r64 as r64
from marble_image import Image
from r63_regression import FIXTURES


class DataEvents(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        source = (FIXTURES/'data276'/Path(data.SCRIPT).name).read_bytes()
        worker = Image(r64.BASE).dump(data.SCRIPT)
        if worker != data.patch(data.SCRIPT, source):
            raise AssertionError('data276 worker differs from release source')
        cls.worker = worker.decode()

    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.state = Path(tmp.name)
        (self.state / 'choice').write_text('null')
        (self.state / 'primary').write_text('0')

    def trigger(self, event='normal'):
        stub = '''event=$1
set -- data
exec 3>&1
sleep() { :; }
log() { case "$3" in confirmed*) echo confirmed ;; esac; }
settings() {
    case "$3" in
        switch_dual_card_slots) cat primary ;;
        user_datacall_sub) echo null ;;
        multi_sim_data_call) cat choice ;;
    esac
}
dumpsys() {
    value=$(cat choice)
    [ "$value" != null ] || value=-1
    echo "defaultDataSubId=$value"
    echo '  Logical SIM slot 0: subId=9'
    echo '  Logical SIM slot 1: subId=3'
    echo 'mSimState[0]=LOADED'
    echo 'mSimState[1]=LOADED'
    echo 'areAllSubscriptionsLoaded=true'
    case "$event" in
        switch) echo 1 >primary ;;
        manual) echo -1 >choice ;;
    esac
}
service() {
    echo "$*" >&3
    [ "$event" != denied ] || return 1
    echo "$5" >choice
}
'''
        result = subprocess.run(['sh', '-s', '--', event], input=stub+self.worker,
                                cwd=self.state, text=True, capture_output=True, timeout=5)
        self.assertEqual(result.stderr, '')
        return result.returncode, result.stdout.splitlines()

    def test_primary_changes_during_query(self):
        self.assertEqual(self.trigger('switch'), (0, ['call isub 31 i32 3', 'confirmed']))
        self.assertEqual(self.trigger(), (0, []))

    def test_manual_disable_during_query(self):
        self.assertEqual(self.trigger('manual'), (0, []))
        self.assertEqual(self.trigger(), (0, []))

    def test_retry_exhaustion_then_new_event(self):
        self.assertEqual(self.trigger('denied'), (1, ['call isub 31 i32 9'] * 9))
        self.assertEqual(self.trigger(), (0, ['call isub 31 i32 9', 'confirmed']))
        self.assertEqual(self.trigger(), (0, []))
