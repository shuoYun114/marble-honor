"""只使用 r59 实际镜像和已签名的覆盖包。临时树仅展开测试涉及的原始文件。"""
from hashlib import sha256
from pathlib import Path
import stat
import subprocess
from tempfile import TemporaryDirectory
import unittest

import marble_about_r62 as previous
import marble_about_r63 as about
import marble_debloat_r63 as debloat
import marble_fan as fan
import marble_glass as glass
import marble_region_r63 as region
from build_marble_glass import BASE
from marble_image import Image
from r46_erofs import inventory


class BaseTest(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tree = Path(tmp.name)
        self.image = Image(BASE)

    def extract(self, path):
        out = self.tree / path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(self.image.dump(path))
        return out

    def test_about(self):
        self.assertEqual(sha256(about.payload()).hexdigest(), about.TARGET)
        old = self.tree / 'r45.apk'
        old.write_bytes(Image(BASE, 'product').dump(about.OLD))
        certs = set()
        for apk in (old, previous.APK, about.APK):
            report = about.tool('apksigner', 'verify', '--verbose', '--print-certs', apk)
            certs.add(next(line.split()[-1] for line in report.splitlines()
                           if 'certificate SHA-256 digest:' in line))
            if apk != about.APK:
                with self.assertRaisesRegex(ValueError, 'AndroidManifest'):
                    about.verify(apk)
        self.assertEqual(len(certs), 3)
        self.assertIn('v3 scheme (APK Signature Scheme v3): true', report)
        self.assertIn('key algorithm: RSA', report)
        self.assertIn('key size (bits): 3072', report)
        xml = about.tool('aapt2', 'dump', 'xmltree', about.APK, '--file', 'AndroidManifest.xml')
        for field in ('local.marble.port.about.r63', 'priority(0x0101001c)=630', 'isStatic(0x0101055a)=true'):
            self.assertIn(field, xml)

    def test_region_and_ai(self):
        nodes = inventory(self.image.path)
        prop = self.extract(glass.PROP)
        self.extract(glass.AGP_PATH)
        script = self.extract(region.SCRIPT)
        fallback = self.extract(region.FALLBACK)
        rc = self.extract(region.RC)
        local = self.extract(fan.PROP)
        glass.apply(self.tree)
        before, original = prop.read_bytes(), script.read_bytes()
        region.apply(self.tree, nodes)
        for p, pin in region.TARGETS.items():
            data = (self.tree / p).read_bytes()
            self.assertEqual(sha256(data).hexdigest(), pin)
            self.assertEqual(nodes[p][1], len(data))
        self.assertEqual(local.read_bytes(), self.image.dump(fan.PROP))
        self.assertEqual(prop.read_bytes().replace(region.LOCALE, b'ro.product.locale=en-US\n'), before)
        for item in ('ro.product.locale=zh-CN', 'ro.product.locale.language=zh',
                     'ro.product.locale.region=CN', 'msc.sys.country=cn'):
            key = item.split('=')[0]
            self.assertEqual([l for f in (prop, local) for l in f.read_text().splitlines()
                              if l.partition('=')[0].strip() == key], [item])
        product = Image(BASE, 'product')
        self.assertIn(b'ro.product.manufacturer=Xiaomi', product.dump('etc/build.prop').splitlines())
        self.assertIn('MiuiCamera.apk', product.children('priv-app/MiuiCamera'))
        patched = script.read_bytes()
        self.assertEqual(patched.replace(region.AI, b''), original)
        self.assertEqual(patched.count(region.AI), 1)
        subprocess.run(['sh', '-n', script], check=True)
        block = region.AI.decode()
        self.assertIn('else\n' + block + 'while true', patched.decode())
        self.assertIn('ro.product.locale.language=zh', fallback.read_text().splitlines())
        self.assertIn('ro.product.locale.region=CN', fallback.read_text().splitlines())
        self.assertIn('on post-fs-data && property:msc.sys.vendorcountry.exist=false\n'
                      '    setprop msc.sys.country cn\n', rc.read_text())
        # 仅模拟 settings，验证首次迁移和之后用户关闭两种情况。
        fake = """
settings() {
    if [ "$1" = get ]; then
        case "$3" in
            marble_ai_init_done) echo "$marker" ;;
            intelliability_enabled) echo 0 ;;
            hiassistant_enabled_0) echo 0 ;;
        esac
    else
        echo "$3=$4"
    fi
}
"""
        for marker in ('null', '1', '2'):
            result = subprocess.check_output(['/bin/sh', '-c', fake + block],
                                             env={'PATH': '', 'marker': marker}, text=True)
            self.assertEqual(result.splitlines(), [] if marker == '2' else
                             ['hiassistant_enabled_0=1', 'marble_ai_init_done=2'])

    def test_restore_missing_default_data(self):
        fake = """
settings() {
    case "$3" in
        marble_ai_init_done) echo 2 ;;
        multi_sim_data_call) echo "$saved" ;;
        switch_dual_card_slots) echo "$slot" ;;
        user_datacall_sub) echo "$pref" ;;
    esac
}
dumpsys() { cat; }
service() { echo "$*" >&2; }
"""
        baseline = """  Logical SIM slot 0: subId=7
  Logical SIM slot 1: subId=12
defaultDataSubId=-1
areAllSubscriptionsLoaded=true
mSimState[0]=LOADED
mSimState[1]=NOT_READY
"""
        for slot, saved, pref, dump, expected in (
            ('0', 'null', 'null', baseline, 'call isub 31 i32 7'),
            ('1', 'null', '1', baseline.replace('NOT_READY', 'LOADED'), 'call isub 31 i32 12'),
            ('0', '12', 'null', baseline, ''),
            ('0', 'null', '1', baseline, ''),
            ('1', 'null', 'null', baseline, ''),
            ('0', 'null', 'null', baseline.replace('=-1', '=12'), ''),
            ('0', 'null', 'null', baseline.replace('=true', '=false'), ''),
            ('0', 'null', 'null', baseline.replace('subId=7', 'subId=-1'), ''),
            ('0', 'null', 'null', '', ''),
        ):
            with self.subTest(slot=slot, saved=saved, pref=pref, dump=dump):
                result = subprocess.run(['sh', '-c', fake + region.AI.decode()],
                                        env={'slot': slot, 'saved': saved, 'pref': pref},
                                        input=dump, text=True, capture_output=True, check=True)
                self.assertEqual(result.stderr.strip(), expected)

    def test_remove_only_approved(self):
        nodes = inventory(self.image.path)
        approved = {'HnCamera2', 'SogouInput_for_Honor', 'HonorBrowser', 'HnVideoYouku',
                    'HnMusicCloudmusic', 'HonorShop', 'MicrosoftYourPhoneCompanion', 'GameCenter', 'HonorWallet'}
        expected = {p for p in nodes if approved.intersection(p.split('/'))}
        self.assertEqual(expected, debloat.REMOVED)
        self.assertEqual({Path(p).name for p in expected if p.endswith('.apk')},
                         {name + '.apk' for name in approved})
        retained = {p: entry for p, entry in nodes.items() if p not in expected}
        core = set('MagicVoice VoiceEngine VisionEngine HihonorAssistant HiHonorBrain HihonorAwareness '
                   'HiBoard HnWeatherClock HnLBSService Settings SystemUI BaiduInput_for_Honor DeskClock '
                   'Calendar TeleService HnMMS FileManagerClient HnSystemManager Gallery2 '
                   'HnStartupGuide WebViewGoogle'.split())
        self.assertTrue(core <= {Path(p).stem for p in retained if p.endswith('.apk')})
        total = 0
        for path in sorted(expected):
            if stat.S_ISDIR(nodes[path][0].mode):
                (self.tree / path).mkdir(parents=True, exist_ok=True)
            else:
                total += self.extract(path).stat().st_size
        settings = self.extract(about.SETTINGS)
        self.assertEqual(debloat.apply(self.tree, nodes), total)
        self.assertEqual(total, 1_078_683_751)
        self.assertGreaterEqual(total, 900 * 1024**2)
        self.assertEqual(nodes, retained)
        self.assertFalse(any((self.tree / p).exists() for p in expected))
        self.assertEqual(sha256(settings.read_bytes()).hexdigest(), about.PINS[about.SETTINGS])


if __name__ == '__main__':
    unittest.main()
