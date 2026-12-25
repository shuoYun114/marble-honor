"""仅在固定 r57 电话 DEX 中恢复 r54 同一成员的 hiddenapi TEST-API 位。"""
from dataclasses import dataclass
from hashlib import sha1
from io import BytesIO
from pathlib import Path
from struct import pack_into, unpack_from
import subprocess
from zipfile import ZipFile
from zlib import adler32

from r46_jar import replace_stored_dex
from r47_sim import EXT, META, SIM, metadata
from stage_r45_system import _check_source

ROOT = Path(__file__).resolve().parent
R54 = ROOT / 'work/dsu/r54-display-trial/system.img'
IMAGE = ROOT / 'linux-dsu/r57-carrier-trial/system.img'
DUMP = Path('/usr/bin/dump.erofs')
PINS = {
    DUMP: 'ae275f5fa3d696cacb26ffa1e010b7d3b0cbab93ee7d1f2c66be4af515580851',
    ROOT / 'r46_jar.py': '598e2201fc5fe584430de816cb63eb49128845e17467187c48b9ff9147d5d6eb',
    ROOT / 'r47_sim.py': '6c5c6b758f504c5fdc71906900ee2d1a4b48493a3fe8a4699af35734b38c21fa',
    ROOT / 'stage_r45_system.py': '03a96afbb7eb7277c0ab628b2bd1c46ba47ca0de0148fe61291d3e81ea6d1362',
}
TEST_API = 0x20
BLOCKED = 2


def read(image, path):
    _check_source(DUMP.read_bytes(), PINS[DUMP], str(DUMP))
    return subprocess.check_output([DUMP, '--cat', '--path=/' + path, image])


def _policies(dex):
    """按 class_data_item 的四组成员顺序读取已固定摘要的 DEX 039。"""
    def uint(pos):
        return unpack_from('<I', dex, pos)[0]

    def uleb(pos):
        value = 0
        for shift in range(0, 35, 7):
            b = dex[pos]
            pos += 1
            value |= (b & 0x7f) << shift
            if b < 128:
                return value, pos
        raise ValueError('无效 ULEB128')

    def string(pos):
        _, start = uleb(pos)  # 保留描述符的原始 MUTF-8 字节。
        return dex[start:dex.index(b'\0', start)]

    if dex[:8] != b'dex\n039\0' or uint(32) != len(dex):
        raise ValueError('DEX 版本或长度不符')
    (table, n_strings, string_ids, n_types, type_ids, n_protos, proto_ids,
     _, field_ids, _, method_ids, n_classes, class_defs) = unpack_from('<13I', dex, 52)
    base, = (uint(p + 8) for p in range(table + 4, table + 4 + 12 * uint(table), 12)
             if uint(p) == 0xf000)  # hiddenapi_class_data_item
    strings = [string(uint(string_ids + 4 * i)) for i in range(n_strings)]
    types = [strings[uint(type_ids + 4 * i)] for i in range(n_types)]
    protos = []
    for i in range(n_protos):
        result, params = unpack_from('<II', dex, proto_ids + 12 * i + 4)
        args = unpack_from(f'<{uint(params)}H', dex, params + 4) if params else ()
        protos.append(b'(' + b''.join(types[t] for t in args) + b')' + types[result])

    classes, members = {}, {}
    policy = base + 4 + 4 * n_classes
    for i in range(n_classes):
        row = class_defs + 32 * i
        owner = types[uint(row)]
        classes[owner] = uint(row + 4)
        pos = uint(row + 24)
        counts = []
        if pos:
            for _ in range(4):
                size, pos = uleb(pos)
                counts.append(size)
        if uint(base + 4 + 4 * i) != (policy - base if any(counts) else 0):
            raise ValueError(f'hiddenapi 类偏移不符 {owner}')
        # 静态字段、实例字段、直接方法、虚方法，各组的成员 ID 差分从零开始。
        for group, count in enumerate(counts):
            method = group >= 2
            ids = method_ids if method else field_ids
            index = 0
            for _ in range(count):
                delta, pos = uleb(pos)
                index += delta
                access, pos = uleb(pos)
                if method:
                    _, pos = uleb(pos)  # code_off
                cls, signature, name = unpack_from('<HHI', dex, ids + index * 8)
                key = owner, strings[name], (protos if method else types)[signature]
                if types[cls] != owner or key in members or dex[policy] >= 128:
                    raise ValueError(f'成员或单字节 hiddenapi 布局不符 {key}')
                members[key] = (access, dex[policy], policy)
                policy += 1
    if policy != base + uint(base) or len(classes) != n_classes:
        raise ValueError('hiddenapi 长度或类数不符')
    return classes, members


@dataclass(frozen=True, kw_only=True)
class _Phone:
    PATH: str
    R54_JAR: str
    R54_TREE: str
    R54_DEX: str
    SOURCE: str
    TREE_SOURCE: str
    DEX_SOURCE: str
    TARGET: str
    TREE_TARGET: str
    DEX_TARGET: str
    restored: int
    added: int

    @property
    def TREE(self):
        return self.PATH + META

    def _restore(self, dex, reference):
        _check_source(dex, self.DEX_SOURCE, 'r57 classes.dex')
        _check_source(reference, self.R54_DEX, 'r54 classes.dex')
        classes, original = _policies(reference)
        current_classes, current = _policies(dex)
        if classes != current_classes or original.keys() - current.keys():
            raise ValueError('类、类访问标志或原有成员不符')
        added = current.keys() - original.keys()
        if len(added) != self.added or any(current[k][1] != BLOCKED for k in added):
            raise ValueError('新增成员数目或 BLOCKED 策略不符')
        offsets = []
        for key, (access, flags, _) in original.items():
            now, policy, pos = current[key]
            if now != access or policy != (flags & ~TEST_API):
                raise ValueError(f'访问标志或 hiddenapi 其余位不符 {key}')
            if flags & TEST_API:
                offsets.append(pos)
        if len(offsets) != self.restored:
            raise ValueError('TEST-API 缺失数量不符')

        result = bytearray(dex)
        for pos in offsets:
            result[pos] |= TEST_API
        result[12:32] = sha1(result[32:]).digest()
        pack_into('<I', result, 8, adler32(result[12:]))
        _check_source(result, self.DEX_TARGET, '恢复 TEST-API 的 classes.dex')
        return bytes(result)

    def patch(self, data):
        _check_source(data, self.SOURCE, self.PATH)
        for path, digest in PINS.items():
            _check_source(path.read_bytes(), digest, str(path))
        jar = read(R54, self.PATH)
        tree = read(R54, self.TREE)
        _check_source(jar, self.R54_JAR, 'r54 ' + self.PATH)
        _check_source(tree, self.R54_TREE, 'r54 ' + self.TREE)
        if metadata(jar) != tree:
            raise ValueError('r54 电话框架与校验树不一致')
        with ZipFile(BytesIO(jar)) as z:
            reference = z.read('classes.dex')
        result = replace_stored_dex(data, 'classes.dex', lambda dex: self._restore(dex, reference))
        _check_source(result, self.TARGET, self.PATH)
        return result

    def patch_tree(self, data, jar):
        _check_source(data, self.TREE_SOURCE, self.TREE)
        _check_source(jar, self.SOURCE, self.PATH)
        if metadata(jar) != data:
            raise ValueError('r57 电话框架与校验树不一致')
        result = metadata(self.patch(jar))
        _check_source(result, self.TREE_TARGET, self.TREE)
        return result


radio = _Phone(
    PATH=SIM, restored=2391, added=2,
    R54_JAR='fe5515f5142910bf5c975a752c93553c0178ffe8d12aa251e9068911d8819a5f',
    R54_TREE='9c0ff3cc0c8350c354e0943c1923b8e569f9d51982b793f52a482ba37c6fca48',
    R54_DEX='eadb63d13100772bc91be10b4f8c734fd9e62e69d20552153a6da18928089e36',
    SOURCE='61d88a6226293ff6d75a781325b2e8722f44debe24fa22f9d891c37f543a78b9',
    TREE_SOURCE='f315153372d2847b584ab4d0fe3b627104806a6de206a6f8be12f0542eb86ac7',
    DEX_SOURCE='277f41aed2926046eb9b2b3e90c5f75549d9265926dd4b0826dcc82dca9d2897',
    TARGET='d5461d733518ee177f4bd8aab6cbbf69a6b10725469fc37258501c823c48daf2',
    TREE_TARGET='68c895b98b9c19a2794c232ea6a1c1b6207d2b972918ef4d22d4dad9772decbf',
    DEX_TARGET='ed5a2620e03f655b2798d8d4a6b49b037623084e9a248d83f2348d0d7646f206',
)
card = _Phone(
    PATH=EXT, restored=334, added=15,
    R54_JAR='50996c19d46b5c3268305d2139d6343634cd04cbab1e1a08b4d3657df3dbdc6b',
    R54_TREE='3392ad887ef6114df0005da3282e694ef66f2160cc646d37639c0cf73272266b',
    R54_DEX='9fad3216c4c5b199a3b7d237a97b595556839f4b26a2d0e1b37fd4233a7a67c8',
    SOURCE='5fd14020332961458bbdc04add9cd56075c8a04c329d8db5f1cb5d1f6c99b30d',
    TREE_SOURCE='7b098eb15bbfd72f1342cff36880fadeacef4a6f4efdb2dbac12623c55a81be6',
    DEX_SOURCE='dc2695c256d50077635fe1aab25b3c7875a013e76e97a636ce4a047ff3c4d194',
    TARGET='b18014c27daf41eeab728cd12d460e594e263487598eea63674c496f6b75cb8d',
    TREE_TARGET='df7d7b98965b43a04b80c01fea62f07a1f89e8269838cc785c842e4b8a070643',
    DEX_TARGET='a1301715d581bd8da64750caea0495311a1560b00f49faa9a1ecfc045adfda32',
)
