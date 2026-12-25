from hashlib import sha256
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from r46_erofs import extract, fingerprints
import stage_r50_product as product


@unittest.skipUnless(product.guide.guide.IMAGE.is_file(), '需 r50 试验镜像')
class ProductTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir='/var/tmp')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.candidate = self.root / 'candidate'
        self.output = self.root / 'product.tar'

    def test_pins_and_unsigned_rejected(self):
        product.prepare(self.candidate)
        self.assertEqual({p.name: sha256(p.read_bytes()).hexdigest() for p in self.candidate.iterdir()},
                         product.PINS)
        self.assertEqual(set(product.PINS), {'MarblePortGuideR50-unsigned.apk', 'MarblePortAboutR50-unsigned.apk',
                                             'MarblePortSystemUIR46-unsigned.apk'})
        with self.assertRaises(FileExistsError):
            product.prepare(self.candidate)
        with self.assertRaises(FileNotFoundError):
            product.stage_product(self.output, self.candidate)
        self.assertFalse(self.output.exists())

    def test_incomplete_or_wrong_baseline(self):
        for key in ('REPORT', 'SYSTEM_REPORT'):
            with patch.object(product, key, '0' * 64), self.assertRaises(ValueError):
                product.prepare(self.candidate)
            self.assertFalse(self.candidate.exists())
        with patch.dict(product.SOURCES, {product.guide.OUTPUT: 'r50-guide-layout'}), self.assertRaises(FileNotFoundError):
            product.prepare(self.candidate)
        self.assertFalse(self.candidate.exists())

    def test_wrong_signature_and_changed_snapshot(self):
        product.prepare(self.candidate)
        folder = self.candidate / 'signed'
        folder.mkdir()
        fake = folder / 'MarblePortSystemUIR46.apk'
        fake.write_bytes((self.candidate / product.UI).read_bytes())
        with self.assertRaises(subprocess.CalledProcessError):
            product.stage_product(self.output, self.candidate)
        self.assertFalse(self.output.exists())
        with patch.object(product.overlays, 'verify_signed', return_value='0' * 64), self.assertRaises(ValueError):
            product.stage_product(self.output, self.candidate)
        self.assertFalse(self.output.exists())

    def test_no_overwrite(self):
        self.output.write_bytes(b'old')
        with self.assertRaises(FileExistsError):
            product.stage_product(self.output, self.candidate)
        self.assertEqual(self.output.read_bytes(), b'old')

    def test_archive_roundtrip(self):
        # 仅验证归档过程，测试数据不会作为签名 APK 发布。
        fixtures = {'overlay/' + name.replace('-unsigned.apk', '.apk'): name.encode()
                    for name in product.PINS}
        with patch.object(product, 'signed_payloads', return_value=fixtures):
            pins = product.stage_product(self.output, self.candidate)
        self.assertEqual(pins, {key: sha256(value).hexdigest() for key, value in fixtures.items()})
        image = self.root / 'product.img'
        subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '-T1533657660',
                        '--preserve-mtime', '--quiet', image, self.output], check=True)
        subprocess.run(['fsck.erofs', '--extract', image], check=True)
        before, after = self.root / 'before', self.root / 'after'
        original = product.baseline()[0]['product']
        old = fingerprints(extract(original, before), before)
        new = fingerprints(extract(image, after), after)
        self.assertEqual(len(old), 191)
        self.assertEqual(len(new), 194)
        for path, digest in pins.items():
            mode, uid, gid, data, attrs, mtime = new.pop(path)
            self.assertEqual((mode, uid, gid, data, mtime), (0o100644, 0, 0, digest, 1533657660000000000))
            self.assertEqual(attrs, {'security.selinux': b'u:object_r:system_file:s0'.hex()})
        self.assertEqual(old, new)
