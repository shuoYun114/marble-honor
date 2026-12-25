"""r45/r46 system 专用离线预检。元数据读自镜像，文件内容交给 fsck.erofs。"""

from dataclasses import dataclass
from hashlib import file_digest
import mmap
import os
from pathlib import Path
import stat
from struct import unpack_from
import subprocess
import tarfile


@dataclass(frozen=True)
class Node:
    mode: int
    uid: int
    gid: int
    mtime: int
    attrs: dict


def _xattrs(data, start, length):
    # r45 只有内联 security.*。不能把共享项、其他命名空间或二进制能力当空值。
    if length < 12 or data[start + 4]:
        raise ValueError('缺失或不支持的 EROFS 扩展属性')
    attrs = {}
    pos, end = start + 12, start + length
    while pos < end:
        name_len, index, size = unpack_from('<BBH', data, pos)
        pos += 4
        if index != 6 or pos + name_len + size > end:
            raise ValueError('不支持的 EROFS 属性条目')
        key = 'security.' + data[pos:pos + name_len].decode('ascii')
        if key in attrs:
            raise ValueError(f'重复属性 {key}')
        pos += name_len
        attrs[key] = data[pos:pos + size]
        pos = (pos + size + 3) & ~3
    if not attrs.get('security.selinux'):
        raise ValueError('缺失 SELinux 标签')
    return attrs


def _children(block):
    first, = unpack_from('<H', block, 8)
    if not first or first % 12 or first > len(block):
        raise ValueError('无效的 EROFS 目录索引')
    for offset in range(0, first, 12):
        nid, start = unpack_from('<QH', block, offset)
        end = unpack_from('<H', block, offset + 20)[0] if offset + 12 < first else len(block)
        if not first <= start < end <= len(block):
            raise ValueError('无效的 EROFS 文件名偏移')
        name = block[start:end].rstrip(b'\0').decode()
        if not name or '/' in name or '\0' in name:
            raise ValueError('无效的 EROFS 文件名')
        if name not in ('.', '..'):
            yield name, nid


def _walk(data, *, lz4_16k=False):
    # 限制为 4 KiB、紧凑 inode、未压缩目录、无共享属性的原生基线布局。
    magic, _, compat, bits, extra, root, count, epoch, ns, blocks, meta, shared = unpack_from(
        '<IIIBBHQQIIII', data, 1024)
    incompat, = unpack_from('<I', data, 1024 + 80)
    # 只允许显式选择的离线 16 KiB 物理簇。逻辑块与 inode 布局仍是 4 KiB 紧凑格式。
    if lz4_16k and (unpack_from('<H', data, 1024 + 84)[0] != 1 or
                    unpack_from('<HHH', data, 1024 + 128) != (14, 65535, 4)):
        raise ValueError('非预期的 LZ4 大簇配置')
    if ((magic, compat, bits, extra, ns, meta, shared, incompat) != (0xe0f5e1e2, 7, 12, 0, 0, 0, 0, 3 if lz4_16k else 1)
            or blocks * 4096 != len(data)):
        raise ValueError('不支持的 EROFS 超级块')
    seen, paths = set(), set()
    pending = [('.', root)]
    while pending:
        path, nid = pending.pop()
        if nid in seen or path in paths:
            raise ValueError(f'不支持硬链接、目录循环或重复路径：{path}')
        seen.add(nid)
        paths.add(path)
        pos = nid * 32
        fmt, icount, mode, links, size, mtime, blk, _, uid, gid, _ = unpack_from('<HHHHIIIIHHI', data, pos)
        if (fmt not in (0, 4, 6) or mtime or not (stat.S_ISDIR(mode) or stat.S_ISREG(mode) or stat.S_ISLNK(mode))
                or (not stat.S_ISDIR(mode) and links != 1)):
            raise ValueError(f'不支持的 EROFS 节点：{path}')
        xlen = 8 + 4 * icount
        attrs = _xattrs(data, pos + 32, xlen)
        yield path, Node(mode, uid, gid, epoch, attrs), size
        if stat.S_ISDIR(mode):
            if fmt == 6:
                raise ValueError('不支持压缩目录')
            children = []
            for offset in range(0, size, 4096):
                length = min(4096, size - offset)
                start = pos + 32 + xlen if fmt == 4 and length < 4096 else blk * 4096 + offset
                for name, child in _children(data[start:start + length]):
                    children.append((name if path == '.' else f'{path}/{name}', child))
            pending.extend(reversed(children))
    if len(seen) != count:
        raise ValueError(f'EROFS 路径数不符：{len(seen)} != {count}')


def inventory(image, *, lz4_16k=False):
    with image.open('rb') as source, mmap.mmap(source.fileno(), 0, access=mmap.ACCESS_READ) as data:
        return {path: (node, size) for path, node, size in _walk(data, lz4_16k=lz4_16k)}


def extract(image, tree, *, lz4_16k=False):
    nodes = inventory(image, lz4_16k=lz4_16k)
    if tree.exists() or tree.is_symlink():
        raise FileExistsError(tree)
    subprocess.run(['fsck.erofs', '--no-preserve', f'--extract={tree}', image], check=True)
    for path, (node, size) in nodes.items():
        info = (tree / path).lstat()
        if stat.S_IFMT(info.st_mode) != stat.S_IFMT(node.mode) or (
                not stat.S_ISDIR(node.mode) and info.st_size != size):
            raise ValueError(f'解压类型或大小不符：{path}')
    if len(nodes) != 1 + sum(1 for _ in tree.rglob('*')):
        raise ValueError('解压路径数与原始镜像不符')
    return nodes


def fingerprints(nodes, tree):
    """与 verify_bridge.inventory(full_metadata=True) 同格式，绝不采用解压目录的宿主 UID。"""
    entries = {}
    for path, (node, _) in nodes.items():
        data = None
        if stat.S_ISREG(node.mode):
            with (tree / path).open('rb') as stream:
                data = file_digest(stream, 'sha256').hexdigest()
        elif stat.S_ISLNK(node.mode):
            data = os.readlink(tree / path)
        attrs = {key: value.hex() for key, value in node.attrs.items()}
        entries[path] = (node.mode, node.uid, node.gid, data, attrs, node.mtime * 1_000_000_000)
    return entries


def repack(image: Path, tree: Path, output: Path):
    nodes = extract(image, tree)
    write_tar(nodes, tree, output)
    return nodes


def write_tar(nodes, tree: Path, output: Path):
    with tarfile.open(output, 'x', format=tarfile.PAX_FORMAT, copybufsize=4 << 20) as archive:
        for path, (node, _) in nodes.items():
            entry = tarfile.TarInfo('.' if path == '.' else './' + path)
            entry.uid, entry.gid, entry.mode = node.uid, node.gid, stat.S_IMODE(node.mode)
            entry.mtime = node.mtime
            entry.pax_headers = {'SCHILY.xattr.' + key: val.decode(errors='surrogateescape')
                                 for key, val in node.attrs.items()}
            if stat.S_ISREG(node.mode):
                with (tree / path).open('rb') as stream:
                    entry.size = os.fstat(stream.fileno()).st_size
                    archive.addfile(entry, stream)
            else:
                if stat.S_ISLNK(node.mode):
                    entry.type = tarfile.SYMTYPE
                    entry.linkname = os.readlink(tree / path)
                else:
                    entry.type = tarfile.DIRTYPE
                archive.addfile(entry)
