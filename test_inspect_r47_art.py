from pathlib import Path
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from struct import pack
import unittest

import inspect_marble_version as version
from inspect_r47_art import WORK, checksums, inspect


class ArtTests(unittest.TestCase):
    def test_retained_cli(self):
        root = Path(__file__).resolve().parent
        if not (root / 'linux-dsu/r58-background-trial/system.img').is_file():
            self.skipTest('需要 r58 镜像')
        with TemporaryDirectory() as tmp:
            # 使用仅保留 Linux 产物的目录，避免依赖其他机器上是否有历史镜像。
            script = Path(tmp) / 'inspect_r47_art.py'
            for name in (script.name, 'marble_image.py', 'build_dsu.py'):
                shutil.copyfile(root / name, Path(tmp) / name)
            (Path(tmp) / 'linux-dsu').symlink_to(root / 'linux-dsu', target_is_directory=True)
            (Path(tmp) / 'prepare_dsu_r18.py').write_text("from pathlib import Path\nWORK = Path('work/dsu')\n")
            result = subprocess.run([sys.executable, '-B', script], cwd=tmp, capture_output=True, text=True)
            self.assertEqual(result.returncode, 0, result.stderr)
            r61_dir = root / 'linux-dsu/r61-marble'
            if (r61_dir / 'system.img').is_file() or any(p.is_file() for p in r61_dir.glob('*.zip')):
                self.assertIn('r61-marble', result.stdout)
                self.assertIn('framework-magic/classes2.dex', result.stdout)
            self.assertIn('r58-background', result.stdout)
            for name in ('radio-touch', 'radio-touch-ims'):
                if (root / 'linux-dsu' / (name + '-preflight/system.img')).is_file():
                    self.assertIn(name + ' {', result.stdout)
            self.assertIn('telephony-common/classes.dex', result.stdout)

    def test_vdex_bounds(self):
        def sample(offset, size):
            return b'vdex027\0' + pack('<4I', 4, 0, offset, size) + bytes(36) + pack('<II', 1, 2)
        self.assertEqual(checksums(sample(60, 8)), (1, 2))
        for data in (b'', sample(0, 4), sample(60, 0), sample(60, 5), sample(60, 12)):
            with self.assertRaises(ValueError):
                checksums(data)

    @unittest.skipUnless((WORK / 'r47-window-trial/system.img').is_file() and shutil.which('dump.erofs'),
                         '需已挂载回读的 r46、r47 镜像')
    def test_release_delta(self):
        old = inspect(WORK / 'r46-compat-trial/system.img')
        new = inspect(WORK / 'r47-window-trial/system.img')
        self.assertEqual(set(old), {'services/classes.dex', 'services/classes2.dex'})
        self.assertEqual(new.keys() - old.keys(), {'telephony-common/classes.dex', 'hnTelephony-common/classes.dex'})
        for key in old:
            self.assertEqual(old[key]['预编译'], new[key]['预编译'])
            self.assertNotEqual(old[key]['当前'], new[key]['当前'])

    def test_r61_archive(self):
        directory = Path(__file__).resolve().parent / 'linux-dsu/r61-marble'
        archives = sorted(p for p in directory.glob('*.zip') if p.is_file())
        if not archives:
            self.skipTest('当前发布目录暂无 r61 候选包')
        self.assertEqual(len(archives), 1)
        archive = archives[0]
        release = version.identify(archive)
        base_six = {'services/classes.dex', 'services/classes2.dex', 'services/classes4.dex',
                    'telephony-common/classes.dex', 'hnTelephony-common/classes.dex', 'framework-magic/classes2.dex'}
        current_seven = base_six | {'services/classes3.dex'}
        stale = inspect(archive)
        self.assertEqual(stale['framework-magic/classes2.dex']['预编译'], '36fa3897')
        if release in ('r61-marble（上一版）', 'r61-marble（二测版）'):
            self.assertEqual(set(stale), base_six)
        elif release == 'r61-marble':
            self.assertEqual(set(stale), current_seven)
            self.assertEqual(stale['services/classes3.dex'], {'预编译': '2e42b2f6', '当前': '904e79f7'})
        else:
            self.fail(f'未受支持的 r61 候选包版本: {release}')
        self.assertEqual(inspect(directory), stale)
