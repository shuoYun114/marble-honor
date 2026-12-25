"""只读 r59 原镜像，回放原厂风扇入口的条件分支。保留 r58 流式过滤回归。"""
from io import BytesIO
from pathlib import Path
import re
import stat
import subprocess
import tarfile
from tempfile import TemporaryDirectory
from unittest import TestCase
from zipfile import ZipFile

import marble_fan as fan
from r46_erofs import inventory, write_tar

IMAGE = Path(__file__).resolve().parent / 'linux-dsu/r58-background-trial/system.img'
MARKER = 'product_h/etc/thermalFanSound'
MEDIA = ('product_h/etc/settings/thermal_fan_image.webp',
         'product_h/etc/settings/thermal_fan_video.webm')


def read(path):
    return subprocess.check_output(['dump.erofs', '--cat', '--path=/' + path, IMAGE])


def archive_bytes(entries):
    stream = BytesIO()
    with tarfile.open(fileobj=stream, mode='w') as archive:
        for item, data in entries:
            archive.addfile(item, BytesIO(data) if data is not None else None)
    return stream.getvalue()


def apply(entries):
    with tarfile.open(fileobj=BytesIO(archive_bytes(entries)), mode='r|') as archive:
        return [(item, archive.extractfile(item).read() if item.isfile() else None)
                for item in fan.filter_entries(archive)]


class FanTests(TestCase):
    @classmethod
    def setUpClass(cls):
        nodes = inventory(IMAGE)
        cls.markers = {path for path in nodes if path.endswith('/thermalFanSound')}
        cls.entries = []
        for path in (MEDIA[0], *(p for p in nodes if p == MARKER or p.startswith(MARKER + '/')), MEDIA[1]):
            node, size = nodes[path]
            item = tarfile.TarInfo('./' + path)
            item.mode, item.uid, item.gid = stat.S_IMODE(node.mode), node.uid, node.gid
            item.mtime = node.mtime
            item.pax_headers = {'SCHILY.xattr.' + k: v.decode() for k, v in node.attrs.items()}
            if stat.S_ISDIR(node.mode):
                item.type, data = tarfile.DIRTYPE, None
            else:
                item.size, data = size, read(path)
            cls.entries.append((item, data))

    def test_r58_fan_unavailable(self):
        self.assertEqual(self.markers, {MARKER})
        after = apply(self.entries)
        # HwCfgFilePolicy.getCfgFileListCommon 用 File.exists()，空目录也会被计数。
        self.assertNotIn('./' + MARKER, [item.name for item, _ in after],
                         'Settings 和 SystemUI 仍可识别 /thermalFanSound')
        self.assertEqual(archive_bytes(after), archive_bytes([self.entries[0], self.entries[-1]]))


ROOT = Path(__file__).resolve().parent
R59 = ROOT / 'linux-dsu/r59-connect/system.img'
PROP = 'product_h/region_comm/china/prop/local.prop'
BOOST = 'msc.magickey.game_boost_fan'
GAME = 'com.hihonor.game.kitserver.gameService.GameServiceImpl$1.sendData'
SOUNDS = {MARKER + '/' + name + '.ogg' for name in ('extremeRacing', 'mechanicalPower', 'sonicTurbine')}
THERMAL = ('product_h/hn_oem/AAK-AN00/hnpg/thermald.xml',
           'product_h/hn_oem/AAK-AN00/xml/thermal_config_cust.xml')


def source(path):
    return subprocess.check_output(['dump.erofs', '--cat', '--path=/' + path, R59])


def methods(package, dex, *targets):
    # 混淆后的 s.P 在同一 DEX 有重名，需要完整类名。
    found = {}
    with TemporaryDirectory(dir=ROOT / 'fan-trim') as tmp, ZipFile(BytesIO(source(package))) as archive:
        path = Path(tmp) / dex
        path.write_bytes(archive.read(dex))
        with subprocess.Popen(['dexdump', '-d', path], stdout=subprocess.PIPE) as proc:
            body = None
            for raw in proc.stdout:
                if b'|[' in raw:
                    name = raw.partition(b'] ')[2].partition(b':')[0].decode()
                    body = None
                    if name in targets:
                        if name in found:
                            raise ValueError(name)
                        body = found[name] = {}
                elif body is not None and b'|' in raw:
                    pc, op = raw.partition(b'|')[2].strip().split(b': ', 1)
                    body[int(pc, 16)] = op.split(b' //')[0].decode()
            if proc.wait() or found.keys() != set(targets):
                raise ValueError(set(targets) - found.keys())
    return found


class R59FanTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.nodes = inventory(R59)
        cls.files = {p: source(p) for p in (PROP, *SOUNDS, *MEDIA, *THERMAL)}
        cls.game = methods('system/app/GameKit/GameKit.apk', 'classes.dex', GAME)[GAME]

    def setUp(self):
        self.tree = Path(self.enterContext(TemporaryDirectory(dir=ROOT / 'fan-trim')))
        for path, data in self.files.items():
            target = self.tree / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(data)
        self.index = self.nodes.copy()

    def game_event(self):
        # GameKit 的单按分支在 00d8 汇回普通游戏处理，00d5 额外发送风扇事件。
        code = self.game
        self.assertIn('endsWith:', code[0xb5])
        self.assertEqual(code[0xbb], 'const-string v0, "1"')
        self.assertEqual(code[0xbd], f'const-string v1, "{BOOST}"')
        self.assertEqual(code[0xbf], 'const-string v2, "0"')
        self.assertIn('SystemPropertiesEx;.get:', code[0xc1])
        self.assertIn('String;.equals:', code[0xc5])
        self.assertEqual(code[0xc9], 'if-eqz v0, 00d8')
        self.assertIn('GameServiceImpl;.k:()V', code[0xd5])
        self.assertIn('LK;.d:', code[0xd8])
        self.assertIn('LK;.h:', code[0xdc])
        props = dict(line.split('=', 1) for line in (self.tree / PROP).read_text().splitlines() if '=' in line)
        boot = Replay({GAME: code}, self.tree)
        boot.calls.update(get=props.get, endsWith=str.endswith)
        self.assertEqual(boot.run(GAME, 0xb3, (0xcb, 0xd8), v8='game,1'), 0xd8)
        return boot.run(GAME, 0xb3, (0xcb, 0xd8), v8='game,0') == 0xcb

    def test_fan_paths(self):
        self.assertTrue(self.game_event())
        fan.apply(self.tree, self.index)
        self.assertFalse((self.tree / MARKER).exists())
        self.assertNotIn(MARKER, self.index)
        self.assertFalse(self.game_event(), '移除音效目录后 GameKit 仍会单独发送风扇按键事件')

    def test_only_one_property_and_four_paths(self):
        fan.apply(self.tree, self.index)
        self.assertEqual(self.index, {p: v for p, v in self.nodes.items() if p not in {MARKER, *SOUNDS}})
        expected = {p: data for p, data in self.files.items() if p not in SOUNDS}
        expected[PROP] = expected[PROP].replace(b'msc.magickey.game_boost_fan=1\n', b'msc.magickey.game_boost_fan=0\n')
        tar = self.tree / 'sample.tar'
        write_tar({p: self.index[p] for p in expected}, self.tree, tar)
        with tarfile.open(tar) as archive:
            self.assertEqual({i.name: archive.extractfile(i).read() for i in archive},
                             {'./' + p: data for p, data in expected.items()})
            info = archive.getmember('./' + PROP)
            node, size = self.nodes[PROP]
            self.assertEqual((info.uid, info.gid, info.mode, info.size, info.mtime),
                             (node.uid, node.gid, stat.S_IMODE(node.mode), size, node.mtime))
            self.assertEqual(info.pax_headers['SCHILY.xattr.security.selinux'], node.attrs['security.selinux'].decode())
        with self.assertRaises(ValueError):
            fan.apply(self.tree, self.index)

    def test_drift_fails_before_changes(self):
        for path in (PROP, *SOUNDS):
            with self.subTest(path=path):
                file = self.tree / path
                file.write_bytes(b'!' + self.files[path][1:])
                with self.assertRaises(ValueError):
                    fan.apply(self.tree, self.index)
                self.assertEqual(file.read_bytes(), b'!' + self.files[path][1:])
                file.write_bytes(self.files[path])
                self.assertEqual(self.nodes, self.index)
                self.assertEqual(self.files, {p: (self.tree / p).read_bytes() for p in self.files})

    def test_unexpected_content_and_symlinks(self):
        extra = self.tree / MARKER / 'unrelated.ogg'
        extra.write_bytes(b'keep')
        with self.assertRaises(ValueError):
            fan.apply(self.tree, self.index)
        self.assertEqual(extra.read_bytes(), b'keep')
        extra.unlink()
        duplicate = {**self.index, 'system/etc/thermalFanSound': self.nodes[MARKER]}
        with self.assertRaises(ValueError):
            fan.apply(self.tree, duplicate)
        original = self.tree / MARKER
        target = original.rename(self.tree / 'real')
        original.symlink_to(target, target_is_directory=True)
        with self.assertRaises(ValueError):
            fan.apply(self.tree, self.index)
        self.assertEqual(self.nodes, self.index)
        self.assertEqual(self.files, {p: (self.tree / p).read_bytes() for p in self.files})

    def test_five_partitions(self):
        images = sorted(R59.parent.glob('*.img'))
        self.assertEqual({p.stem for p in images}, {'system', 'vendor', 'odm', 'product', 'system_ext'})
        hits = {(image.name, p) for image in images for p in inventory(image) if p.endswith('/thermalFanSound')}
        self.assertEqual(hits, {('system.img', MARKER)})


POLICY = 'hihonor.cust.HwCfgFilePolicy.getCfgFileListCommon'
DRAWER = 'com.hihonor.settingslib.drawer.s.P'
ENTRY = 'com.hihonor.settingslib.drawer.s.E'
SEARCH = 'com.android.settings.search.k.e'
INDEX = 'com.android.settings.thermalfan.ThermalFanFeaturesSettings$a.b'
BOOST_MENU = 'com.android.settings.boost.BoostSettingsProvider.call'
TILE = 'com.android.systemui.qs.tiles.impl.fan.domain.interactor.FanTileDataInteractor.availability'
ICON = 'com.android.systemui.statusbar.phone.HwPhoneStatusBarPolicy.<init>'
OBSERVERS = 'com.android.systemui.observer.SystemUIObserver.initMaps'
ASSISTANT = 'com.hihonor.gameassistant.buoywindow.util.CoolingFanUtils.e'
MANAGER = 'j50.j'
DETECT = 'com.hihonor.detectrepair.assistdetect.fan.FanDetectFragment$a.b'


class Replay:
    """只执行原厂的入口判断，桩代替 Android 上下文和文件策略目录。"""

    def __init__(self, code, tree):
        self.code = code
        self.fields = {'e': -1, 'c': -1, 'b': 0, 'TRUE': 1, 'Companion': 1, 'a': 1}
        self.calls = {'getCfgFileList': lambda path, kind: self.lookup(tree, path, kind),
                      'size': len, 'isEmpty': lambda items: int(not items), 'equals': lambda x, y: int(x == y),
                      'valueOf': lambda v: v, 'flowOf': lambda v: v, 'P': lambda: self.run(DRAWER),
                      'a': lambda x, y: int(x == y), 'constructor-impl': lambda x: x,
                      'isFailure-impl': lambda x: 0, 'exceptionOrNull-impl': lambda x: 0}

    @staticmethod
    def lookup(tree, path, kind):
        if (path, kind) != ('/thermalFanSound', 0):
            raise AssertionError((path, kind))
        directory = tree / 'product_h/etc' / path.lstrip('/')
        return [directory] if directory.exists() else []

    def run(self, method, pc=0, stops=(), **regs):
        code = self.code[method]
        steps = dict(zip(code, list(code)[1:]))
        while pc not in stops:
            op, _, arg = code[pc].partition(' ')
            args = arg.split(', ')
            dest = args[0]
            if op in ('return', 'return-object'):
                return regs[dest]
            if op.startswith('const-string'):
                regs[dest] = args[1].strip('"')
            elif op.startswith('const'):
                regs[dest] = int(args[1].split()[-1])
            elif op.startswith('move-result'):
                regs[dest] = result
            elif op == 'move':
                regs[dest] = regs[args[1]]
            elif op.startswith('sget'):
                regs[dest] = self.fields[args[-1].split(';.')[1].split(':')[0]]
            elif op.startswith('sput'):
                self.fields[args[-1].split(';.')[1].split(':')[0]] = regs[dest]
            elif op.startswith('invoke'):
                name = arg.split(';.')[1].split(':')[0]
                if name not in ('<init>', 'getClass', 'w'):
                    result = self.calls[name](*(regs[v] for v in re.findall(r'v\d+', arg.partition('}')[0])))
            elif op == 'xor-int/2addr':
                regs[dest] ^= regs[args[1]]
            elif op.startswith('if-'):
                value = regs[dest]
                other = 0 if op.endswith('z') else regs[args[1]]
                if {'if-eq': value == other, 'if-ne': value != other,
                        'if-le': isinstance(value, int) and value <= other}[op.removesuffix('z')]:
                    pc = int(args[-1], 16)
                    continue
            elif op == 'goto':
                pc = int(dest, 16)
                continue
            elif op not in ('new-instance', 'check-cast', 'monitor-enter', 'monitor-exit'):
                raise AssertionError((method, pc, code[pc]))
            pc = steps[pc]
        return pc


class R59FanMenuTests(TestCase):
    @classmethod
    def setUpClass(cls):
        settings = 'system/priv-app/Settings/Settings.apk'
        ui = 'system/priv-app/SystemUI/SystemUI.apk'
        cls.code = {}
        for package, dex, targets in [
                ('system/framework/framework.jar', 'classes6.dex', [POLICY]),
                (settings, 'classes4.dex', [DRAWER, ENTRY]),
                (settings, 'classes3.dex', [SEARCH, INDEX]),
                (settings, 'classes2.dex', [BOOST_MENU]),
                (ui, 'classes.dex', [OBSERVERS]),
                (ui, 'classes2.dex', [TILE, ICON]),
                ('system/priv-app/GameAssistant/GameAssistant.apk', 'classes2.dex', [ASSISTANT]),
                ('system/priv-app/HnSystemManager/HnSystemManager.apk', 'classes.dex', [MANAGER]),
                ('system/priv-app/HnDetectRepair/HnDetectRepair.apk', 'classes.dex', [DETECT])]:
            cls.code.update(methods(package, dex, *targets))

    def test_policy_uses_directory_existence(self):
        self.assertIn('getCfgPolicyDir:', self.code[POLICY][0xe])
        self.assertIn('File;.<init>:', self.code[POLICY][0x1a])
        self.assertIn('File;.exists:', self.code[POLICY][0x1d])
        self.assertEqual(self.code[POLICY][0x21], 'if-eqz v6, 0026')
        self.assertIn('ArrayList;.add:', self.code[POLICY][0x23])
        self.assertIn('ThermalFanFeaturesSettings;', self.code[SEARCH][0x2c0])
        self.assertIn('SearchIndexableResource;', self.code[INDEX][0xb])
        self.assertIn('ObserverFanState;', self.code[OBSERVERS][0x593])
        self.assertIn('ObserverFanSpinState;', self.code[OBSERVERS][0x5a6])
        self.assertEqual(self.code[ICON][0x231], 'const-string v7, "/thermalFanSound"')
        self.assertIn('updateFanStatebarIcon:', self.code[ICON][0x55c])
        self.assertIn('isEmpty:', self.code[ASSISTANT][0x4c])

    def test_original_empty_and_removed(self):
        with TemporaryDirectory(dir=ROOT / 'fan-trim') as tmp:
            tree = Path(tmp)
            for path in (*SOUNDS, PROP):
                (tree / path).parent.mkdir(parents=True, exist_ok=True)
                (tree / path).write_bytes(source(path))
            for state in ('original', 'removed', 'empty'):
                if state == 'removed':
                    fan.apply(tree, inventory(R59))
                elif state == 'empty':
                    (tree / MARKER).mkdir()
                expected = state != 'removed'
                boot = Replay(self.code, tree)
                with self.subTest(state=state):
                    self.assertEqual(boot.run(DRAWER), expected)
                    self.assertEqual(boot.run(ENTRY, 0x13d, (0x14b, 0x14c),
                                              v10='com.android.settings.Settings$ThermalFanSettingsActivity') == 0x14c, expected)
                    self.assertEqual(boot.run(SEARCH, 0x2ba, (0x2c0, 0x2c8)) == 0x2c0, expected)
                    self.assertEqual(boot.run(INDEX, 5, (0xb, 0x18)) == 0xb, expected)
                    self.assertEqual(boot.run(BOOST_MENU, 0x39, (0x3f, 0x40)) == 0x3f, expected)
                    self.assertEqual(boot.run(TILE), expected)
                    self.assertEqual(boot.run(OBSERVERS, 0x56d, (0x58d, 0x5b3), v4=0) == 0x58d, expected)
                    self.assertEqual(boot.run(ICON, 0x544, (0x55c, 0x55f), v7='/thermalFanSound', v6=0) == 0x55c, expected)
                    self.assertEqual(boot.run(ASSISTANT), expected)
                    self.assertEqual(boot.run(MANAGER), expected)
                    self.assertEqual(boot.run(DETECT, 7, (0x1d, 0x34)) == 0x34, expected)
