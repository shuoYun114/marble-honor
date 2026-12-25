"""r46 产品分区签名门槛和真实 r45 全量归档回归。"""

from hashlib import sha256
from pathlib import Path
import shutil
import subprocess
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from prepare_dsu_r18 import WORK
from r46_erofs import extract, fingerprints
import stage_r46_product as product


class ProductTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(dir='/var/tmp')
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.output = self.root / 'product.tar'

    def test_refuse_unsigned(self):
        for name in product.PATHS:
            (self.root / name).write_bytes(b'unsigned')
        with self.assertRaisesRegex(FileNotFoundError, '缺少已签名'):
            product.stage_product(self.output, self.root)
        self.assertFalse(self.output.exists())

    def test_copy_must_match_verified_bytes(self):
        signed = self.root / 'signed'
        signed.mkdir()
        for path in product.PATHS.values():
            (signed / Path(path).name).write_bytes(b'changed')
        with patch.object(product, 'verify_signed', return_value='a' * 64), self.assertRaisesRegex(ValueError, '发生变化'):
            product.stage_product(self.output, self.root)
        self.assertFalse(self.output.exists())

    def test_no_overwrite(self):
        self.output.write_bytes(b'existing')
        with self.assertRaises(FileExistsError):
            product.stage_product(self.output, self.root)
        self.assertEqual(self.output.read_bytes(), b'existing')

    @unittest.skipUnless((WORK / 'r45/product.img').is_file() and (WORK / 'r45/system.img').is_file()
                         and all(map(shutil.which, ('fsck.erofs', 'mkfs.erofs'))), '需 r45 镜像和 erofs-utils')
    def test_only_add_two_files(self):
        # 只验证归档操作，临时目录内用两个可区分的测试字节串，不发布或伪造签名。
        fixtures = {'overlay/MarblePortAboutR46.apk': b'about', 'overlay/MarblePortSystemUIR46.apk': b'ui'}
        self.assertEqual(set(product.PATHS.values()), fixtures.keys())
        with patch.object(product, 'signed_payloads', return_value=fixtures):
            pins = product.stage_product(self.output, self.root)
        self.assertEqual(pins, {key: sha256(value).hexdigest() for key, value in fixtures.items()})
        image = self.root / 'test.img'
        subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '-T1533657660',
                        '--quiet', image, self.output], check=True)
        before, after = self.root / 'before', self.root / 'after'
        old = fingerprints(extract(WORK / 'r45/product.img', before), before)
        new = fingerprints(extract(image, after), after)
        self.assertEqual(len(old), 191)
        self.assertEqual(len(new), 193)
        for path, digest in pins.items():
            mode, uid, gid, data, attrs, mtime = new.pop(path)
            self.assertEqual((mode, uid, gid, data, mtime), (0o100644, 0, 0, digest, 1533657660000000000))
            self.assertEqual(attrs, {'security.selinux': b'u:object_r:system_file:s0'.hex()})
        self.assertEqual(old, new)
