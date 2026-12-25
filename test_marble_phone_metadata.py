"""从两代镜像取真实 JAR，以 dexdump 独立核对逐成员策略及指令。"""
from hashlib import sha1, sha256
from io import BytesIO
from pathlib import Path
from struct import unpack_from
import subprocess
from tempfile import NamedTemporaryFile
from unittest import TestCase, mock
from zipfile import ZipFile
from zlib import adler32

import marble_phone_metadata as phone
from r47_sim import metadata

DEXDUMP = Path('/usr/bin/dexdump')
DEXDUMP_PIN = '860eac6a099ae2b3f0e39a1c7e43272f8bab48440c19a941e3fc87de099d7bd6'


def classes(jar):
    with ZipFile(BytesIO(jar)) as z:
        return z.read('classes.dex')


def disassemble(dex):
    """按 dexdump 的输出顺序记录完整描述符，另对去掉 hiddenapi 行的反汇编求摘要。"""
    owners, members, code = {}, {}, sha256()
    scratch = Path(__file__).resolve().with_name('phone-metadata')
    scratch.mkdir(exist_ok=True)
    if sha256(DEXDUMP.read_bytes()).hexdigest() != DEXDUMP_PIN:
        raise ValueError('dexdump 摘要不符')
    with NamedTemporaryFile(suffix='.dex', dir=scratch) as file:
        file.write(dex)
        file.flush()
        with subprocess.Popen([DEXDUMP, '-d', '-n', file.name], stdout=subprocess.PIPE) as proc:
            for raw in proc.stdout:
                if raw.startswith((b'Processing ', b'Opened ')):
                    continue
                if raw.startswith(b'      hiddenapi '):
                    members[key] = (members[key][0], int(raw.split()[2], 16))
                    continue
                code.update(raw)
                if raw.startswith(b'  Class descriptor'):
                    owner = raw.split(b"'")[1]
                elif raw.startswith(b'  Access flags'):
                    owners[owner] = int(raw.split()[3], 16)
                elif raw.startswith(b'      name '):
                    name = raw.split(b"'")[1]
                elif raw.startswith(b'      type '):
                    key = (owner, name, raw.split(b"'")[1])
                elif raw.startswith(b'      access '):
                    if key in members:
                        raise AssertionError(key)
                    members[key] = (int(raw.split()[2], 16), 0)
        if proc.returncode:
            raise subprocess.CalledProcessError(proc.returncode, proc.args)
    return owners, members, code.digest()


class PhoneMetadataTests(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inputs = {}
        for module in (phone.radio, phone.card):
            jar = phone.read(phone.IMAGE, module.PATH)
            cls.inputs[module] = (phone.read(phone.R54, module.PATH), jar, module.patch(jar))

    def check_restored(self, reference, candidate):
        missing = [key for key, policy in reference.items() if candidate.get(key) != policy]
        self.assertEqual(len(missing), 0, f'原有成员访问标志或 TEST-API 等策略不一致 {missing[:1]}')

    def test_access_code_and_only_test_api_bytes(self):
        # 独立于补丁读取器，用反汇编顺序及已核对的 r57 hiddenapi 区起点检查原始字节。
        for module, count, new, lost, base in ((phone.radio, 47636, 2, 2391, 5673400),
                                                (phone.card, 11683, 15, 334, 1958912)):
            with self.subTest(path=module.PATH):
                reference, before, after = map(classes, self.inputs[module])
                owners, original, _ = disassemble(reference)
                old_classes, old, old_code = disassemble(before)
                new_classes, patched, new_code = disassemble(after)
                self.assertEqual(owners, old_classes)
                self.assertEqual(owners, new_classes)
                self.assertEqual(old_code, new_code)
                self.assertEqual(len(original), count)
                self.assertEqual(len(old), count + new)
                self.assertEqual(original.keys() - old.keys(), set())
                self.assertTrue(list(old) == list(patched))
                for key, (access, flags) in original.items():
                    self.assertEqual(old[key], (access, flags & ~0x20), key)
                for key in old.keys() - original.keys():
                    self.assertEqual(old[key][1], 2, key)
                    self.assertEqual(patched[key], old[key], key)
                with self.assertRaisesRegex(AssertionError, f'{lost} != 0'):
                    self.check_restored(original, old)
                self.check_restored(original, patched)

                start = base + 4 + 4 * len(owners)
                for dex, members in ((before, old), (after, patched)):
                    self.assertEqual(unpack_from('<I', dex, base)[0], start - base + len(members))
                    self.assertTrue(dex[start:start + len(members)] == bytes(p for _, p in members.values()))
                    self.assertEqual(dex[12:32], sha1(dex[32:]).digest())
                    self.assertEqual(unpack_from('<I', dex, 8)[0], adler32(dex[12:]))

                # 仅回退这批原成员的标记与头校验字段，须逐字节等于 r57 并重现同一断言。
                rollback = bytearray(after)
                rollback[8:32] = before[8:32]
                for pos, key in enumerate(old, start):
                    if key in original and original[key][1] & 0x20:
                        self.assertEqual(after[pos] ^ before[pos], 0x20, key)
                        rollback[pos] = before[pos]
                self.assertTrue(rollback == before, '存在 DEX 头和指定标记以外的改动')
                with self.assertRaisesRegex(AssertionError, f'{lost} != 0'):
                    self.check_restored(original, disassemble(rollback)[1])

    def test_jar_tree_pins_and_layout(self):
        for module, (_, before, after) in self.inputs.items():
            with self.subTest(path=module.PATH):
                tree = phone.read(phone.IMAGE, module.TREE)
                result = module.patch_tree(tree, before)
                self.assertEqual(metadata(before), tree)
                self.assertEqual(metadata(after), result)
                for data, pin in ((before, module.SOURCE), (tree, module.TREE_SOURCE),
                                  (classes(before), module.DEX_SOURCE), (classes(after), module.DEX_TARGET),
                                  (after, module.TARGET), (result, module.TREE_TARGET)):
                    self.assertEqual(sha256(data).hexdigest(), pin)
                with ZipFile(BytesIO(after)) as z:
                    self.assertIsNone(z.testzip())
                    entry = z.getinfo('classes.dex')
                    central = z.start_dir
                    for item in z.infolist():
                        if item is entry:
                            break
                        central += 46 + sum(unpack_from('<HHH', after, central + 28))
                # 除原位 DEX、局部头 CRC 和中央目录 CRC，JAR 中一字节也不能改。
                local = entry.header_offset
                start = local + 30 + sum(unpack_from('<HH', after, local + 26))
                restored = bytearray(after)
                for pos, n in ((start, entry.file_size), (local + 14, 4), (central + 16, 4)):
                    restored[pos:pos + n] = before[pos:pos + n]
                self.assertTrue(restored == before)

    def test_reject_wrong_input_reference_and_tool(self):
        for module, (reference, jar, patched) in self.inputs.items():
            with self.subTest(path=module.PATH):
                tree = phone.read(phone.IMAGE, module.TREE)
                for bad in (reference, patched):
                    with self.assertRaises(ValueError):
                        module.patch(bad)
                    with self.assertRaises(ValueError):
                        module.patch_tree(tree, bad)
                    with self.assertRaises(ValueError):
                        module.patch_tree(metadata(bad), jar)
                with mock.patch.dict(phone.PINS, {phone.DUMP: '0' * 64}), self.assertRaises(ValueError):
                    module.patch(jar)
                for inputs in ((jar, tree), (reference, tree)):
                    with mock.patch.object(phone, 'read', side_effect=inputs), self.assertRaises(ValueError):
                        module.patch(jar)

    def test_reject_member_or_policy_drift(self):
        # 对解析后的记录模拟缺失、访问标志变化、其他位变化和新增成员策略变化。
        module = phone.card
        reference, dex, _ = map(classes, self.inputs[module])
        original = phone._policies(reference)
        owners, current = phone._policies(dex)
        key = next(k for k, (_, flags, _) in original[1].items() if flags & 0x20)
        added = next(iter(current.keys() - original[1].keys()))
        access, flags, offset = current[key]
        for bad in ({k: v for k, v in current.items() if k != key},
                    current | {key: (access ^ 1, flags, offset)},
                    current | {key: (access, flags ^ 0x10, offset)},
                    current | {added: (current[added][0], 0, current[added][2])}):
            with mock.patch.object(phone, '_policies', side_effect=[original, (owners, bad)]):
                with self.assertRaisesRegex(ValueError, '原有成员|访问标志|BLOCKED'):
                    module._restore(dex, reference)
