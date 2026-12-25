import json
import subprocess
import unittest
from zipfile import ZipFile
from pathlib import Path
import marble_repair276 as repair


class Repair(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        old = (Path(__file__).resolve().parent / 'marble-r64/fixtures/repair276'
               / Path(repair.idle.SCRIPT).name).read_bytes()
        cls.script = repair.worker(old)

    def replay(self, stored='null', preference='null', ready=1, slot=0):
        body = self.script.decode().split('marble_restore_data_card()', 1)[1].split('while true;', 1)[0]
        stub = f'''settings() {{
    case "$3" in
        multi_sim_data_call) echo {stored} ;;
        user_datacall_sub) echo {preference} ;;
        switch_dual_card_slots) echo {slot} ;;
    esac
}}
sleep() {{ tick=$((tick + 1)); }}
dumpsys() {{
    echo "defaultDataSubId=-1"
    if [ "$tick" -ge {ready} ]; then
        echo "  Logical SIM slot 0: subId=1"
        echo "  Logical SIM slot 1: subId=8"
        echo "mSimState[0]=LOADED"
        echo "mSimState[1]=LOADED"
        echo "areAllSubscriptionsLoaded=true"
    fi
}}
service() {{ echo "$tick $*" >&3; }}
exec 3>&1
marble_restore_data_card()'''
        return subprocess.check_output(['sh'], input=stub+body+'wait\n', text=True, timeout=3).splitlines()

    def test_delayed_sim(self):
        self.assertEqual(self.replay(), ['1 call isub 31 i32 1'])
        self.assertEqual(self.replay(ready=4), ['4 call isub 31 i32 1'])
        self.assertEqual(self.replay(ready=6, slot=1), ['6 call isub 31 i32 8'])
        self.assertEqual(self.replay(ready=7), [])

    def test_keep_selection(self):
        for value in ['-1','1','8']:
            self.assertEqual(self.replay(stored=value), [])
        self.assertEqual(self.replay(preference='1'), [])
        self.assertEqual(self.replay(slot=-1), [])

    def test_frozen_inputs(self):
        for path, pin in repair.PINS.items():
            data = self.script if path == repair.idle.SCRIPT else (repair.ROOT / repair.FILES[path]).read_bytes()
            self.assertEqual(repair.sha256(data).hexdigest(), pin)
        subprocess.run(['sh','-n'], input=self.script, check=True)

    def test_editor_scope(self):
        config = json.loads((repair.ROOT / 'gallery-compat.json').read_text())
        self.assertEqual(config['scopes'], ['com.miui.gallery','com.miui.mediaeditor'])
        with ZipFile(repair.ROOT / 'gallery-compat.apk') as apk:
            dex = apk.read('classes.dex')
            for token in [b'getOrCreateActivityResourcesStructLocked', b'NoSuchMethodException', b'mFactory2', b'cd.f']:
                self.assertIn(token, dex)

    def test_wallet_and_ui(self):
        with ZipFile(repair.ROOT / 'wallet-compat.apk') as apk:
            dex = apk.read('classes.dex')
            for token in [b'sendStateChangedBroadcast', b'isUserForeground', b'android.se.omapi.extra.READER_STATE',
                          b'android.se.omapi.extra.READER_NAME', b'android.se.omapi.action.SECURE_ELEMENT_STATE_CHANGED']:
                self.assertIn(token, dex)
            self.assertNotIn(b'sendBroadcastAsUser', dex)
        with ZipFile(repair.ROOT / 'MarbleHookSettings.apk') as apk:
            dex = apk.read('classes.dex')
            for token in [b'showScopes', b'moduleCard', b'marble_scope_', b'META-INF/xposed/scope.list', b'assets/xposed_init']:
                self.assertIn(token, dex)
            self.assertNotIn(b'org.lsposed.manager', dex)
