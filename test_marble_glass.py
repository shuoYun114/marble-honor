"""从原厂 DEX 回放窗口、面板和动态锁屏的分支。属性、配置和壁纸用内存桩。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory
from unittest import TestCase
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import marble_glass as glass
from prepare_dsu_r18 import AGP_PATH
from stage_r50_system import read

ROOT = Path(__file__).resolve().parent / 'linux-dsu'
IMAGE = ROOT / 'r59-connect/system.img'
UI = 'system/priv-app/SystemUI/SystemUI.apk'
FRAMEWORK = 'system/framework/framework.jar'
OVERLAY = 'product_h/overlay/frameworkResHnextOverlay.apk'
ABS = 'AbsLayoutParams.<clinit>'
VIEW = 'HnViewBlurController.<clinit>'
SUPPORT = 'TransparentModeConst.<clinit>'
CREATE = 'HwSystemUIApplication.onCreate'
MODE = 'TransparentModeManager.getTransparentModeState'
ENABLED = 'TransparentModeManager.isTransparentModeOn'
LIQUID = 'TransparentModeManager.isLiquidBlurType'
NOTIFY = 'NotificationBackgroundView.onDraw'
TILE = 'QSTileBaseView.<init>'
BLUR = 'SystemUiUtil.isBlurEnable'
ALLOW = 'SystemUiUtil.isNonBlurForceClose'
WINDOW = 'SystemUiUtil.isKeyguardWindowBlurEnable'
LOCK = 'HnViewBlurControllerImpl.isSupportRealTimeBlurOnKeyguard'


def methods(jar, dex, targets):
    found = {}
    with TemporaryDirectory() as tmp, ZipFile(BytesIO(jar)) as z:
        path = Path(tmp) / dex
        path.write_bytes(z.read(dex))
        with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE) as proc:
            body = None
            for raw in proc.stdout:
                if b'|[' in raw:
                    name = raw.partition(b'] ')[2].partition(b':')[0].decode().rsplit('.', 2)
                    key = '.'.join(name[-2:])
                    body = None
                    if key in targets:
                        if key in found:
                            raise ValueError(f'目标方法不唯一 {key}')
                        body = found[key] = {}
                elif body is not None and b'|' in raw:
                    pc, op = raw.partition(b'|')[2].decode().strip().split(': ', 1)
                    if ', #float ' in op and ' // #' in op:
                        op = op.partition(', #float ')[0] + ', #int ' + str(int(op.split(' // #')[1], 16))
                    body[int(pc, 16)] = op.split(' //')[0]
            if proc.wait() or found.keys() != set(targets):
                raise ValueError(f'回读失败 {dex} {set(targets) - found.keys()}')
    return found


class Replay:
    def __init__(self, code, props, mode=0x220000, dynamic=True, space=False, music=False, closed=False):
        self.code = code
        self.fields = dict(mIsTransparentModeOn=0, mBlurType=0, mIsTransparentSwitchOn=0,
                           mIsBlurForceClose=closed, mContext=1, sInstance=1)
        self.calls = dict(get=props.get, equals=lambda a, b: int(a == b), getInt=lambda key, default: int(props.get(key, default)),
                          getBoolean=lambda key, default: int(props.get(key, default)),
                          getTransparentMode=mode, getObserver=1, getInstance=1, getInst=1,
                          getResources=1, getInteger=2, isDynamicLockscreenWallpaper=dynamic,
                          isSpacePhotoLockscreenWallpaper=space, isInMusicKeyguardMode=music,
                          isNonBlurForceClose=lambda *_: self.run(ALLOW),
                          isBlurEnable=lambda *_: self.run(BLUR),
                          isKeyguardWindowBlurEnable=lambda *_: self.run(WINDOW),
                          isTransparentModeOn=lambda *_: self.run(ENABLED))
        self.run(ABS)

    def start_ui(self, themed=False):
        self.run(VIEW)
        # 只跳过颜色数组和资源查找。默认 is_lite_transparent_mode 为 false。
        flags = {}
        self.run(SUPPORT, 0, (0x27,), flags)
        flags['v0'] = 0
        self.run(SUPPORT, 0x85, regs=flags)
        if self.run(CREATE, 0x217, (0x21b, 0x2c9)) == 0x21b:
            # 已有通知控制器。两组主题色的默认值分别相等。
            regs = {'v1': 0}
            self.run(MODE, 0xc, (0x2b,), regs)
            regs.update(v8=themed)
            self.fields['mIsTransparentModeOn'] = self.run(MODE, 0x6a, regs=regs)

    def panels(self):
        return (self.run(NOTIFY, 0x82, (0x88, 0x9b)) == 0x88,
                self.run(TILE, 0x155, (0x15b, 0x163)) == 0x15b,
                bool(self.run(LOCK)))

    def run(self, method, pc=0, stops=(), regs=None):
        ops = self.code[method]
        steps = dict(zip(ops, list(ops)[1:]))
        r = {} if regs is None else regs
        while pc not in stops:
            op, _, arg = ops[pc].partition(' ')
            a = arg.split(', ')
            dst = a[0]
            if op == 'return-void': return
            if op == 'return': return r[dst]
            if op.startswith('const-string'): r[dst] = a[1].strip('"')
            elif op.startswith('const'): r[dst] = int(a[1].split()[-1])
            elif op.startswith('move-result'): r[dst] = result
            elif op == 'xor-int/2addr': r[dst] ^= r[a[1]]
            elif op == 'move': r[dst] = r[a[1]]
            elif op == 'and-int/2addr': r[dst] &= r[a[1]]
            elif op.startswith(('sget', 'iget', 'sput', 'iput')):
                field = a[-1].split(';.')[1].split(':')[0]
                if 'put' in op: self.fields[field] = r[dst]
                else: r[dst] = self.fields[field]
            elif op.startswith('invoke'):
                call = arg.split(';.')[1].split(':')[0]
                if call != '<init>':
                    stub = self.calls[call]
                    result = stub(*(r.get(k) for k in re.findall(r'v\d+', arg.partition('}')[0]))) if callable(stub) else stub
            elif op.startswith('if-'):
                same = r[dst] == (0 if op.endswith('z') else r[a[1]])
                if same == op.startswith('if-eq'):
                    pc = int(a[-1], 16)
                    continue
            elif op.startswith('goto'):
                pc = int(dst, 16)
                continue
            elif op not in ('nop', 'new-instance', 'check-cast'):
                raise AssertionError((method, pc, ops[pc]))
            pc = steps[pc]
        return pc


def properties(data):
    return dict(line.split('=', 1) for line in data.decode().splitlines() if '=' in line and not line.startswith('#'))


class GlassTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.source = read(IMAGE, glass.PROP)
        cls.config = read(IMAGE, AGP_PATH)
        cls.ui = read(IMAGE, UI)
        cls.code = methods(read(IMAGE, FRAMEWORK), 'classes4.dex', [ABS])
        cls.code.update(methods(cls.ui, 'classes.dex', [CREATE, LOCK]))
        cls.code.update(methods(cls.ui, 'classes2.dex', [NOTIFY, TILE, BLUR, ALLOW, WINDOW]))
        cls.code.update(methods(cls.ui, 'classes4.dex', [SUPPORT, VIEW, MODE, ENABLED, LIQUID]))

    def test_ui_after_late_agp(self):
        props = properties(glass.patch(self.source))
        boot = Replay(self.code, props)
        props[glass.WINDOW] = '1'  # AGP 在框架类初始化之后才写入
        boot.start_ui()
        self.assertEqual(boot.panels(), (True, True, True), '通知、控制中心或动态锁屏仍跳过模糊')
        self.assertTrue(boot.run(LIQUID))
        self.assertTrue(boot.fields['VIEW_BLUR_ENABLE'])
        self.assertTrue(boot.fields['WINDOW_BLUR_ENABLE'])

    def test_before_and_after_agp(self):
        for source, late, expected in ((self.source, True, False), (self.source, False, True),
                                       (glass.patch(self.source), True, True),
                                       (glass.patch(self.source), False, True)):
            with self.subTest(late=late, patched=source != self.source):
                props = properties(source)
                if not late:
                    props[glass.WINDOW] = '1'
                boot = Replay(self.code, props)
                boot.start_ui()
                props[glass.WINDOW] = '1'
                self.assertEqual(boot.panels(), (expected,) * 3)
                self.assertEqual(boot.run(LIQUID), expected)
                self.assertTrue(boot.fields['VIEW_BLUR_ENABLE'])
                self.assertTrue(boot.fields['SYSTEMUI_TWICE_BLUR'])

    def test_user_choices_and_wallpaper(self):
        for args, transparent, liquid, lock in [
                ({'mode': 0x120000}, False, False, False),
                ({'mode': 0x210000}, True, False, True),
                ({'dynamic': False}, True, True, False),
                ({'space': True}, True, True, False),
                ({'music': True}, True, True, False),
                ({'closed': True}, True, True, False)]:
            with self.subTest(args=args):
                boot = Replay(self.code, properties(glass.patch(self.source)), **args)
                boot.start_ui()
                self.assertEqual(boot.panels(), (transparent, transparent, lock))
                self.assertEqual(boot.run(LIQUID), liquid)
        boot = Replay(self.code, properties(glass.patch(self.source)))
        boot.start_ui(themed=True)
        self.assertFalse(boot.run(ENABLED))
        self.assertFalse(boot.run(LIQUID))

    def test_resource_and_code_assumptions(self):
        self.assertIn('getTransparentModeState:', self.code[CREATE][0x243])
        self.assertIn('mIsTransparentModeOn:', self.code[CREATE][0x247])
        self.assertIn('systemui_current_transparent_mode', self.code[CREATE][0x24f])
        self.assertIn('getBoolean:', self.code[SUPPORT][0x81])
        self.assertEqual(self.code[SUPPORT][0x7e], 'const v3, #int ' + str(0x7f0500c0))
        self.assertEqual(self.code[WINDOW][0xf], 'const v2, #int ' + str(0x020b0018))
        self.assertEqual(sha256(self.ui).hexdigest(),
                         '4fb28153c2c3e87cd64932b87a5f29645684d37b45d8023e20645a1bcd96755b')
        with TemporaryDirectory() as tmp:
            def resources(data):
                apk = Path(tmp) / 'source.apk'
                apk.write_bytes(data)
                return subprocess.check_output(['aapt2', 'dump', 'resources', apk], text=True)
            ui = resources(self.ui)
            self.assertRegex(ui, r'0x7f0500c0 bool/is_lite_transparent_mode\s+\(\) false')
            for name in ('qs_bg_tint_on', 'qs_customize_background_color1'):
                colors = [re.search(r'color/' + name + suffix + r'\s+\(\) (\S+)', ui)[1]
                          for suffix in ('', '_default')]
                self.assertEqual(*colors)
            overlay = resources(read(IMAGE, OVERLAY))
            self.assertRegex(overlay, r'integer/config_dynamic_wallpaper_window_blur_type\s+\(\) 2')
            self.assertRegex(overlay, r'string/hn_transparent_material_glass\s+\(\) "11"')

    def test_only_agp_window_default(self):
        config = ET.fromstring(self.config)
        changed = glass.patch(self.source)
        self.assertEqual(changed.replace(b'magic_agp_window_blur_effect_enable=1\n', b'', 1), self.source)
        for key, group, switch in [(glass.VIEW, glass.VIEW, 'switch'),
                                    (glass.WINDOW, 'magic_window_blur_effect_config', 'blur_switch')]:
            nodes = config.findall(f'Params[@name="{group}"]/animation_param[@name="{switch}"]')
            self.assertEqual([x.get('value') for x in nodes], ['1'])
            self.assertEqual([line for line in changed.decode().splitlines() if line.startswith(key + '=')],
                             [key + '=1'])
        for bad in (changed, self.source[:-1], self.source + b'magic_agp_window_blur_effect_enable=0\n'):
            with self.assertRaises(ValueError):
                glass.patch(bad)

    def test_agp_mismatch_cannot_change_tree(self):
        with TemporaryDirectory() as tmp:
            tree = Path(tmp)
            config, prop = tree / AGP_PATH, tree / glass.PROP
            for path in (config, prop):
                path.parent.mkdir(parents=True)
            prop.write_bytes(self.source)
            config.write_bytes(self.config + b' ')
            with self.assertRaises(ValueError):
                glass.apply(tree)
            self.assertEqual(prop.read_bytes(), self.source)
            config.write_bytes(self.config)
            glass.apply(tree)
            self.assertEqual(prop.read_bytes(), glass.patch(self.source))

    def test_repack_cannot_change_other_files_or_metadata(self):
        from build_marble_glass import check_payload
        prop = (0o100600, 0, 0, glass.SOURCE, {'security.selinux': '00'}, 1)
        base = {glass.PROP: prop, 'system/other': prop}
        good = {**base, glass.PROP: (*prop[:3], glass.TARGET, *prop[4:])}
        check_payload(base, good)
        for bad in (base, {**good, 'system/other': good[glass.PROP]}, {**good, 'extra': prop},
                    {glass.PROP: good[glass.PROP]}, {**good, glass.PROP: (*good[glass.PROP][:4], {}, 1)}):
            with self.assertRaises(ValueError):
                check_payload(base, bad)
