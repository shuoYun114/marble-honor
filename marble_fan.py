"""marble r59-connect 的 system.img 解包阶段。只关闭产品层的风扇能力声明。"""

from hashlib import sha256
import stat

MARKER = 'product_h/etc/thermalFanSound'
PROP = 'product_h/region_comm/china/prop/local.prop'
SOURCE = '33a1520bbda7bfd2bf57b99bec49ce3601612e959ff9bb153ce01fda2516f70d'
TARGET = 'b13c99dbc61a349a462d1396333ba3ed31fc40d1797858325081860b1d9e46f8'
SOUNDS = {
    MARKER + '/extremeRacing.ogg': '563a7d2f9a30af18e806800ec87d36c1c4de720abc7a337ba1e715762d0b65a8',
    MARKER + '/mechanicalPower.ogg': '37b85c2f2f6658c83584c4b5881dceda81074ba46bde63269eb3b620cb230910',
    MARKER + '/sonicTurbine.ogg': 'cdcddbfdb830c8176353d4a6a9e59b7a14c5a2878282a1e9c678a7b4c80b193e',
}
REMOVED = frozenset({MARKER, *SOUNDS})


def filter_entries(archive):
    """兼容 r58 的音效标志过滤。r59 构建用 apply 同时处理游戏按键。"""
    for entry in archive:
        path = entry.name.removeprefix('./')
        if path != MARKER and not path.startswith(MARKER + '/'):
            yield entry


def patch(content):
    """GameKit 的单按事件只读这个开关，不检查 HwCfgFilePolicy。"""
    if sha256(content).hexdigest() != SOURCE:
        raise ValueError(f'r59 风扇属性基线不符 {PROP}')
    result = content.replace(b'msc.magickey.game_boost_fan=1\n', b'msc.magickey.game_boost_fan=0\n', 1)
    if sha256(result).hexdigest() != TARGET:
        raise ValueError(f'风扇属性输出不符 {PROP}')
    return result


def apply(tree, nodes):
    """对 r46_erofs.extract 返回的临时解包树和节点表原地操作，随后用同一表 write_tar。"""
    # HwCfgFilePolicy 按 File.exists() 计数，空目录、其他策略目录下的同名项也会命中。
    markers = {p for p in nodes if 'thermalFanSound' in p.split('/')}
    if markers != REMOVED or PROP not in nodes or not stat.S_ISDIR(nodes[MARKER][0].mode):
        raise ValueError('r59 system 风扇节点集合不符')
    if tree.is_symlink():
        raise ValueError('拒绝链接解包树')
    for path in (MARKER, PROP):
        target = tree / path
        if target.resolve() != tree.resolve() / path:
            raise ValueError(f'拒绝链接路径 {path}')
    directory = tree / MARKER
    if not directory.is_dir() or {p.relative_to(tree).as_posix() for p in directory.iterdir()} != SOUNDS.keys():
        raise ValueError('风扇音效目录不符')
    for path in (*SOUNDS, PROP):
        target = tree / path
        node, size = nodes[path]
        if (not stat.S_ISREG(node.mode) or target.is_symlink() or not target.is_file()
                or target.stat().st_nlink != 1 or target.stat().st_size != size):
            raise ValueError(f'风扇文件类型或大小不符 {path}')
        if path in SOUNDS and sha256(target.read_bytes()).hexdigest() != SOUNDS[path]:
            raise ValueError(f'风扇音效基线不符 {path}')

    prop = tree / PROP
    prop.write_bytes(patch(prop.read_bytes()))
    for path in SOUNDS:
        (tree / path).unlink()
    directory.rmdir()
    for path in REMOVED:
        del nodes[path]
