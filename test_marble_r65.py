"""Offline r65 release, event and fast-charge regression checks."""
from contextlib import redirect_stdout
from hashlib import sha256
from io import StringIO
import json
from pathlib import Path
import subprocess
import unittest
from unittest.mock import patch

from build_marble_glass import digest
from inspect_marble_version import identify
from marble_image import Image
import marble_about_r64 as about64
import marble_about_r65 as about
import marble_r64 as r64
import marble_r65 as r
from marble_data276 import RC, SCRIPT


class Release(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = Image(r.OUT / r.NAME)

    def test_version_and_readback(self):
        self.assertEqual(identify(r.OUT / r.NAME), r.RELEASE)
        self.assertEqual(identify(r.BASE), 'r63-marble-data276')
        self.assertEqual((r.OUT / r.NAME).stat().st_size, 9594176158)
        self.assertEqual(digest(r.OUT / r.NAME),
                         'e368242b4495a45ea2e97cf971938c2e2765ed47f84dedd2725e69274865462c')
        report = json.loads((r.OUT / r.NAME.replace('.zip', '.verification.json')).read_text())
        self.assertEqual(report['sha256'], digest(r.OUT / r.NAME))
        self.assertEqual(report['archive_bytes'], (r.OUT / r.NAME).stat().st_size)
        checksum = r.OUT / (r.NAME + '.sha256')
        self.assertEqual(checksum.read_text().strip(),
                         f'{report["sha256"]}  {r.NAME}')
        base = json.loads(r.BASE_RECORD.read_text())
        changed = {name for name, row in report['entries'].items()
                   if row['sha256'] != base[name.removesuffix('.img') + '_a']['sha256']}
        self.assertEqual(changed, {'system.img', 'product.img', 'vendor.img'})
        for name in ('system_ext.img', 'odm.img'):
            self.assertEqual(report['entries'][name]['sha256'],
                             base[name.removesuffix('.img') + '_a']['sha256'])

    def test_default_version_and_host_readback(self):
        from test_inspect_marble_version import cli
        self.assertEqual(cli(), (0, f'框架匹配 {r.RELEASE}\n', ''))
        from check_marble_276 import offline
        with redirect_stdout(StringIO()) as output:
            offline()
        self.assertIn('SurfaceFlinger and QTI composer identified', output.getvalue())

    def test_all_trial_pins_and_rejects_each_mixed_payload(self):
        self.assertEqual(len(r.PINS), 7)
        self.assertEqual(len(about.TOOLS), 16)
        self.assertEqual(tuple(name for _, name, *_ in about.TOOLS[-8:]),
                         ('面对面翻译', '镜子', '速记', '荣耀互联', '键鼠共享', '屏幕共享', '无线投屏', '无线显示器'))
        self.assertEqual(about.TOOLS[-2][4], 'com.android.settings.Settings$WifiDisplaySettingsActivity')
        self.assertEqual(about.TOOLS[-1][4], 'com.hihonor.associateassistant.WFDSettingsActivityAlias')
        released = Image(r.OUT / r.NAME)
        baseline = Image(r.BASE)
        original_dump = Image.dump
        for path, pin in r.PINS.items():
            self.assertEqual(sha256(released.dump(path)).hexdigest(), pin, path)
            part = 'vendor' if path in r.VENDOR else ('product' if path.startswith('overlay/') else 'system')
            if part == 'product':
                old_payload = about64.APK.read_bytes()
            elif part == 'vendor':
                old_payload = r64.display_properties(original_dump(Image(r.BASE, 'vendor'), 'build.prop'))
            else:
                old_payload = r64.system_payload(path, original_dump(baseline, path))
            if sha256(old_payload).hexdigest() == pin:
                continue
            def mixed(image, requested, option='--cat', *, path=path, old_payload=old_payload):
                if image.path == r.OUT / r.NAME and requested == path:
                    return old_payload
                return original_dump(image, requested, option)
            with self.subTest(path=path), patch.object(Image, 'dump', mixed):
                with self.assertRaises(ValueError):
                    identify(r.OUT / r.NAME)

    def test_honor_tools(self):
        about.verify(about.APK)
        about.check_targets(self.image)
        product = Image(r.OUT / r.NAME, 'product')
        overlays = product.children('overlay')
        self.assertIn(about.PATH.rsplit('/', 1)[-1], overlays)
        self.assertNotIn(about64.PATH.rsplit('/', 1)[-1], overlays)
        self.assertEqual(sha256(product.dump(about.PATH)).hexdigest(), about.TARGET)
        for package, path in (('com.hihonor.controlcenter', 'system/priv-app/DeviceControlCenter/DeviceControlCenter.apk'),
                              ('com.hihonor.mirror', 'system/priv-app/HnMirror/HnMirror.apk'),
                              ('com.hihonor.notepad', 'system/priv-app/HnNotePad/HnNotePad.apk')):
            with self.subTest(package=package):
                import tempfile
                from pathlib import Path
                with tempfile.TemporaryDirectory() as directory:
                    apk = Path(directory) / 'target.apk'
                    apk.write_bytes(self.image.dump(path))
                    manifest = subprocess.check_output(
                        ['aapt2', 'dump', 'xmltree', apk, '--file', 'AndroidManifest.xml'], text=True)
                    self.assertIn(f'A: package="{package}"', manifest)
        for name in ('MarbleHookSettings.apk', 'marblehook-builtin.apk'):
            manifest = subprocess.check_output(
                ['aapt2', 'dump', 'badging', r.ASSETS / 'out' / name], text=True)
            self.assertIn("versionCode='65' versionName='r65'", manifest)
        self.assertEqual(self.image.dump('system/framework/marblehook/marblehook-core.dex'),
                         (r64.ASSETS / 'out/marblehook-core.dex').read_bytes())

    def test_rejects_old_overlay_and_extra_registered_module(self):
        original_dump = Image.dump

        def old_overlay(image, path, option='--cat'):
            if image.path == r.OUT / r.NAME and path == about.PATH:
                return about64.APK.read_bytes()
            return original_dump(image, path, option)

        with patch.object(Image, 'dump', old_overlay):
            with self.assertRaisesRegex(ValueError, 'r65 关于手机'):
                identify(r.OUT / r.NAME)

        original_children = Image.children

        def extra_module(image, path):
            names = original_children(image, path)
            if image.path == r.OUT / r.NAME and path == 'system/etc/marblehook/modules.d':
                return names | {'unregistered.json'}
            return names

        with patch.object(Image, 'children', extra_module):
            with self.assertRaisesRegex(ValueError, 'r65 模块登记清单'):
                identify(r.OUT / r.NAME)

    def test_overlay_list_rejects_old_or_missing_r65(self):
        old, new = about64.PATH.rsplit('/', 1)[-1], about.PATH.rsplit('/', 1)[-1]
        base_old = Path(about.OLD).name
        original = Image.children
        for source, add, remove in ((r.OUT / r.NAME, {old}, set()),
                                    (r.OUT / r.NAME, set(), {new}),
                                    (r.BASE, {new}, set()), (r.BASE, set(), {base_old})):
            def mixed(image, path):
                names = original(image, path)
                return (names | add) - remove if path == 'overlay' else names

            with self.subTest(source=source, add=add, remove=remove), patch.object(Image, 'children', mixed):
                with self.assertRaisesRegex(ValueError, '关于手机'):
                    identify(source)

    def test_build_worker_matches_archive(self):
        from build_marble_r65 import preflight, verify_image
        from marble_r64 import SCRIPT as refresh
        worker = self.image.dump(refresh)
        rc = self.image.dump(RC)
        subprocess.run(['sh', '-n'], input=worker, check=True)
        self.assertEqual(worker, r.workers(refresh, Image(r.BASE).dump(refresh)))
        self.assertEqual(rc, r.workers(RC, Image(r.BASE).dump(RC)))
        self.assertEqual(rc.count(b'on property:debug.tracing.plug_type=* && property:sys.boot_completed=1'), 1)
        self.assertIn(b'    restart marble_charge_sync\n', rc)
        self.assertIn(b'if [ "$TICK" -ge 6 ]', worker)
        preflight()
        verify_image(r.OUT / r.NAME)


class ChargeReplay(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.script = Image(r.OUT / r.NAME).dump(r.SCRIPT).decode()

    def run_charge(self, *, plug='1', stop=27, status_change=False, failed_until=-1,
                   usb=False, broadcast_failures=0, script=None):
        stub = '''
set -- charge
exec 3>&2
TICK=0
STOP=%d
BROADCAST_LIMIT=%d
log() { printf '%%s %%s\\n' "$TICK" "$*" >&3; }
getprop() {
    case "$1" in
        sys.boot_completed) echo 1 ;;
        debug.tracing.plug_type) echo '%s' ;;
        *) return 1 ;;
    esac
}
dumpsys() {
    log battery
    if [ "$TICK" -lt %d ]; then
        echo '  AC powered: true'
        return
    fi
    if [ "$TICK" -ge 10 ] && [ '%s' = true ]; then
        current=1800000
    else
        current=3300000
    fi
    if [ '%s' = true ]; then
        printf '  AC powered: false\\n  USB powered: true\\n  status: 2\\n  Max charging current: %%s\\n  Max charging voltage: 10000000\\n' "$current"
    else
        printf '  AC powered: true\\n  USB powered: false\\n  status: 2\\n  Max charging current: %%s\\n  Max charging voltage: 10000000\\n' "$current"
    fi
}
am() {
    log "$@"
    case "$TICK:$BROADCAST_LIMIT" in
        0:*[1-9]|2:[2-9]|6:[3-9]) echo 'Broadcast wait for finish timeout'; return 0 ;;
    esac
    echo 'Broadcast completed: result=0'
}
sleep() {
    log "sleep $1"
    clock=$((clock + $1))
    [ "$clock" -lt "$STOP" ] || exit 0
}
''' % (stop, broadcast_failures, plug, failed_until, str(status_change).lower(), str(usb).lower())
        result = subprocess.run(['sh', '-s'], input=stub + (script or self.script), text=True,
                                capture_output=True, timeout=5, check=True)
        return [line.split(' ', 1) for line in result.stderr.splitlines()]

    def test_slow_poll_and_current_status(self):
        log = self.run_charge(status_change=True)
        samples = [(int(tick), text) for tick, text in log if text == 'battery']
        self.assertEqual([tick for tick, _ in samples], [0, 2, 4, 6, 16, 26])
        self.assertEqual([text.rsplit(' ', 1)[-1] for tick, text in log if 'quick_charge_status' in text],
                         ['3', '3', '2', '2'])
        self.assertEqual([text.rsplit(' ', 1)[-1] for _, text in log if text.startswith('sleep ')],
                         ['2', '2', '2', '10', '10', '10'])

    def test_unplug_clears_once_and_exits(self):
        log = self.run_charge(plug='0')
        self.assertEqual([text.rsplit(' ', 1)[-1] for _, text in log if 'quick_charge_status' in text], ['0'])
        self.assertFalse(any(text == 'battery' for _, text in log))
        self.assertFalse(any(text.startswith('sleep ') for _, text in log))

    def test_failed_queries_keep_backoff_then_recover(self):
        log = self.run_charge(stop=15, failed_until=14)
        self.assertEqual([int(tick) for tick, text in log if text == 'battery'], [0, 2, 6, 14])
        self.assertEqual([text.rsplit(' ', 1)[-1] for _, text in log if text.startswith('sleep ')],
                         ['2', '4', '8', '10'])
        self.assertEqual([(int(tick), text.rsplit(' ', 1)[-1]) for tick, text in log
                          if 'quick_charge_status' in text], [(14, '3')])
    def test_failed_broadcast_retries_and_reconnects(self):
        log = self.run_charge(stop=27, broadcast_failures=2)
        self.assertEqual([(int(tick), text.rsplit(' ', 1)[-1]) for tick, text in log
                          if 'quick_charge_status' in text],
                         [(0, '3'), (2, '3'), (6, '3'), (16, '3'), (26, '3')])
        unplug = self.run_charge(plug='0')
        reconnect = self.run_charge(plug='2')
        self.assertEqual([text.rsplit(' ', 1)[-1] for _, text in unplug
                          if 'quick_charge_status' in text], ['0'])
        self.assertEqual([text.rsplit(' ', 1)[-1] for _, text in reconnect
                          if 'quick_charge_status' in text], ['3', '3', '3', '3'])

    def test_usb_and_300_second_poll_work(self):
        usb_log = self.run_charge(usb=True, stop=27)
        self.assertEqual([int(tick) for tick, text in usb_log if text == 'battery'], [0, 2, 4, 6, 16, 26])
        old_worker = r64.workers(r.SCRIPT, Image(r.BASE).dump(r.SCRIPT)).decode()
        old_log = self.run_charge(stop=300, script=old_worker)
        new_log = self.run_charge(stop=300)
        old_samples = [text for _, text in old_log if text == 'battery']
        new_samples = [text for _, text in new_log if text == 'battery']
        self.assertEqual(len(old_samples), 150)
        self.assertEqual(len(new_samples), 33)
        self.assertLess(len(new_samples), len(old_samples))


if __name__ == '__main__':
    unittest.main()
