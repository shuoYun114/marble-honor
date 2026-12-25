"""本机缺少 erofsfuse 时，用系统 FUSE3 和 dump.erofs 提供只读镜像挂载。"""

from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory

from r46_erofs import inventory


def mount(image: Path, target: Path):
    if not target.is_dir() or target.is_symlink() or any(target.iterdir()):
        raise ValueError('挂载点必须是空目录')
    with image.open('rb') as source, TemporaryDirectory() as tmp:
        fd = source.fileno()
        backing = f'/proc/self/fd/{fd}'
        nodes = inventory(Path(backing))
        index = bytearray()
        for path, (node, size) in nodes.items():
            name = ('/' if path == '.' else '/' + path).encode()
            index.extend(struct.pack('<6I', len(name), node.mode, node.uid, node.gid, size, node.mtime))
            index.extend(name)
            for key in ('security.selinux', 'security.capability'):
                value = node.attrs.get(key, b'')
                index.extend(struct.pack('<I', len(value)))
                index.extend(value)
            if node.attrs.keys() - {'security.selinux', 'security.capability'}:
                raise ValueError(f'不支持的属性：{path}')
        binary = Path(tmp) / 'r46-erofs-ro'
        flags = subprocess.check_output(['pkg-config', '--cflags', '--libs', 'fuse3', 'glib-2.0'], text=True)
        subprocess.run(['cc', '-O2', '-Wall', '-Werror', Path(__file__).with_suffix('.c'),
                        '-o', binary, *flags.split()], check=True)
        subprocess.run([binary, backing, target.resolve()], pass_fds=(fd,), input=index, check=True)
        if not target.is_mount():
            raise RuntimeError('FUSE 挂载失败')


if __name__ == '__main__':
    mount(*map(Path, sys.argv[1:]))
