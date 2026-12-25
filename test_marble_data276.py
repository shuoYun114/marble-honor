import subprocess
import unittest
from pathlib import Path
import marble_data276 as data
from r63_regression import FIXTURES


class DualSim(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        root = FIXTURES / 'data276'
        worker = (root / Path(data.SCRIPT).name).read_bytes()
        rc = (root / Path(data.RC).name).read_bytes()
        cls.script = data.patch(data.SCRIPT, worker).decode()
        cls.rc = data.patch(data.RC, rc)

    def test_artifacts(self):
        self.assertEqual(data.sha256(self.script.encode()).hexdigest(), data.PINS[data.SCRIPT])
        self.assertEqual(data.sha256(self.rc).hexdigest(), data.PINS[data.RC])
        self.assertEqual(self.rc.count(b'service marble_data_restore '), 1)
        self.assertIn(b'on property:gsm.sim.state=* && property:sys.boot_completed=1', self.rc)
        self.assertNotIn('marble_restore_data_card', self.script)
        subprocess.run(['sh','-n'], input=self.script, text=True, check=True)

    def replay(self, slot=0, pref='null', stored='null', current=-1, ready=1, mode='ok'):
        stub = f'''set -- data
slot={slot} pref={pref} stored={stored} active={current} loaded_at={ready} mode={mode}
exec 3>&1
tries=0 tick=0
''' + '''sleep() { tick=$((tick+1)); }
settings() {
    case "$3" in
        switch_dual_card_slots) echo "$slot" ;;
        user_datacall_sub) echo "$pref" ;;
        multi_sim_data_call) echo "$stored" ;;
        *) exit 2 ;;
    esac
}
dumpsys() {
    echo "defaultDataSubId=$active"
    [ "$tick" -ge "$loaded_at" ] || return 0
    echo '  Logical SIM slot 0: subId=1'
    echo '  Logical SIM slot 1: subId=8'
    echo 'mSimState[0]=LOADED'
    [ "$mode" = inactive ] || echo 'mSimState[1]=LOADED'
    echo 'areAllSubscriptionsLoaded=true'
}
service() {
    echo "$*" >&3
    tries=$((tries+1))
    case "$mode" in
        ignored) [ "$tries" -gt 1 ] || return 0 ;;
        changed) stored=8; active=8; return 0 ;;
        partial) stored=$5; return 0 ;;
    esac
    active=$5 stored=$5
}
log() { case "$3" in confirmed*) echo verified ;; esac; }
'''
        result = subprocess.run(['sh'], input=stub+self.script, text=True, capture_output=True, timeout=3)
        self.assertEqual(result.stderr,'')
        return result.returncode, result.stdout.splitlines()

    def test_both_slots(self):
        for slot, sub in [(0,1),(1,8)]:
            for pref in ['null', slot]:
                self.assertEqual(self.replay(slot=slot, pref=pref, ready=8), (0,[f'call isub 31 i32 {sub}','verified']))

    def test_binder_success_without_effect(self):
        self.assertEqual(self.replay(slot=1,mode='ignored'), (0,['call isub 31 i32 8']*2+['verified']))
        self.assertEqual(self.replay(mode='partial'),(1,['call isub 31 i32 1']))

    def test_keep_manual_choice(self):
        for stored in ['-1','1','8']:
            self.assertEqual(self.replay(stored=stored), (0,[]))
        self.assertEqual(self.replay(mode='changed'),(0,['call isub 31 i32 1']))
        for params in [dict(current=8),dict(slot=1,mode='inactive'),dict(slot=-1),dict(pref=1),dict(slot=1,pref=0)]:
            self.assertEqual(self.replay(**params),(1,[]))
