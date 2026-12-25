"""r59 system 白名单。九包 manifest 均不发布 library/static-library/sdk-library。
权限 XML 中有授权、初始状态和备份名单，无指向这些目录的共享库，也无对应 overlay。
移除荣耀相机和荣耀钱包，product 分区的 MiuiCamera 和系统 WebView 均保留。
"""
from hashlib import sha256
import stat

from build_marble_glass import BASE
from r46_erofs import inventory

ROOTS = (
    'product_h/region_comm/china/app/HnCamera2',
    'product_h/region_comm/china/app/SogouInput_for_Honor',
    'product_h/region_comm/china/app/HonorBrowser',
    'system/app/HnVideoYouku',
    'system/app/HnMusicCloudmusic',
    'system/delapp/HonorShop',
    'system/priv-app/MicrosoftYourPhoneCompanion',
    'system/priv-app/GameCenter',
    'system/priv-app/HonorWallet',
)
PREFIXES = tuple(p + '/' for p in ROOTS)
# 用 r59 的路径、文件大小和目录标记锁定完整清单，避免维护 188 行重复路径。
SIZES = {p: size if stat.S_ISREG(node.mode) else None
         for p, (node, size) in inventory(BASE / 'system.img').items()
         if p in ROOTS or p.startswith(PREFIXES)}
if sha256(repr(sorted(SIZES.items())).encode()).hexdigest() != (
        '1a3d059a4acce5962b0363595044608ee122de22e61e4c6dfc70c125f20abc02'):
    raise ValueError('r59 精简清单不符')
REMOVED = frozenset(SIZES)
FREED_BYTES = sum(size or 0 for size in SIZES.values())


def apply(tree, nodes):
    if {p for p in nodes if p in ROOTS or p.startswith(PREFIXES)} != REMOVED:
        raise ValueError('待删节点清单不符')
    for root in ROOTS:
        if (tree / root).resolve() != tree.resolve() / root:
            raise ValueError(f'拒绝链接路径 {root}')
    actual = set(ROOTS)
    for root in ROOTS:
        actual.update(p.relative_to(tree).as_posix() for p in (tree / root).rglob('*'))
    if actual != REMOVED:
        raise ValueError('解包目录与精简清单不符')
    for path, size in SIZES.items():
        info = (tree / path).lstat()
        node, length = nodes[path]
        if (stat.S_IFMT(node.mode) != stat.S_IFMT(info.st_mode) or
                (size is None and not stat.S_ISDIR(info.st_mode)) or
                (size is not None and not (stat.S_ISREG(info.st_mode) and info.st_size == length == size))):
            raise ValueError(f'待删节点类型或大小不符 {path}')
    for path in sorted(REMOVED, reverse=True):
        if SIZES[path] is None:
            (tree / path).rmdir()
        else:
            (tree / path).unlink()
        del nodes[path]
    return FREED_BYTES


if __name__ == '__main__':
    print(*sorted(REMOVED), sep='\n')
    print(f'{len(REMOVED)} 项，共释放 {FREED_BYTES} 字节')
