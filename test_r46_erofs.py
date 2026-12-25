"""用真实 EROFS 小镜像检查非特权重打包，尤其是软链接模式和二进制扩展属性。"""

from io import BytesIO
import os
from pathlib import Path
import shutil
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest

from r46_erofs import inventory, repack

LABEL = 'u:object_r:system_file:s0'
CAP = b'\x01\x00\x00\x02\xc0' + bytes(15)


def pack(archive, image):
    subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '-T1533657660',
                    '--quiet', image, archive], check=True)


@unittest.skipUnless(all(map(shutil.which, ('mkfs.erofs', 'fsck.erofs'))), '需 erofs-utils')
class ReadbackTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.src = self.root / 'original.tar'
        self.image = self.root / 'original.img'
        self.tree = self.root / 'tree'
        self.after = self.root / 'after.tar'
        with tarfile.open(self.src, 'w', format=tarfile.PAX_FORMAT) as archive:
            for name in ('.', './bin', './bin/toolbox', './bin/ls'):
                entry = tarfile.TarInfo(name)
                entry.uid, entry.gid = 0, 2000
                entry.mode = 0o755
                entry.mtime = 1533657660
                entry.pax_headers = {'SCHILY.xattr.security.selinux': LABEL}
                stream = None
                if name == './bin/toolbox':
                    entry.mode = 0o750
                    entry.pax_headers['SCHILY.xattr.security.capability'] = CAP.decode(errors='surrogateescape')
                    payload = b'tool' * 4096
                    entry.size = len(payload)
                    stream = BytesIO(payload)
                elif name == './bin/ls':
                    entry.type = tarfile.SYMTYPE
                    entry.linkname = 'toolbox'
                else:
                    entry.type = tarfile.DIRTYPE
                archive.addfile(entry, stream)
        pack(self.src, self.image)

    def test_image_roundtrip(self):
        nodes = repack(self.image, self.tree, self.after)
        dest = self.root / 'new.img'
        pack(self.after, dest)
        self.assertEqual(inventory(dest), nodes)

    @unittest.skipUnless(os.geteuid() and os.access('/dev/fuse', os.R_OK | os.W_OK)
                         and all(map(shutil.which, ('cc', 'pkg-config', 'fusermount3', 'dump.erofs')))
                         and subprocess.run(['pkg-config', '--exists', 'fuse3', 'glib-2.0']).returncode == 0,
                         '需普通用户可用的 FUSE3 与编译工具')
    def test_fuse_readonly_mount(self):
        from r46_mount import mount
        from r46_erofs import extract, fingerprints
        from verify_bridge import inventory as mounted_inventory

        self.tree.mkdir()
        other = self.root / 'extracted'
        expected = fingerprints(extract(self.image, other), other)
        try:
            mount(self.image, self.tree)
            self.assertTrue(self.tree.is_mount())
            flags = os.ST_RDONLY | os.ST_NODEV | os.ST_NOSUID | os.ST_NOEXEC
            self.assertEqual(os.statvfs(self.tree).f_flag & flags, flags)
            self.assertEqual(mounted_inventory(self.tree, full_metadata=True), expected)
            with self.assertRaises(OSError):
                (self.tree / 'bin/toolbox').write_bytes(b'changed')
        finally:
            if self.tree.is_mount():
                subprocess.run(['fusermount3', '-u', '--', self.tree], check=True)

    def test_symlink_mode(self):
        repack(self.image, self.tree, self.after)
        with tarfile.open(self.after) as tar:
            link = tar.getmember('./bin/ls')
            self.assertEqual(link.mode, 0o755)
            self.assertEqual(link.linkname, 'toolbox')

    def test_identity_and_xattrs(self):
        repack(self.image, self.tree, self.after)
        with tarfile.open(self.after) as tar:
            item = tar.getmember('./bin/toolbox')
            self.assertEqual((item.uid, item.gid, item.mode, item.mtime), (0, 2000, 0o750, 1533657660))
            self.assertEqual(item.pax_headers['SCHILY.xattr.security.selinux'], LABEL)
            self.assertEqual(item.pax_headers['SCHILY.xattr.security.capability'].encode(errors='surrogateescape'), CAP)
            self.assertEqual(tar.extractfile(item).read(), b'tool' * 4096)
