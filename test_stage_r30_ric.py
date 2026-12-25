"""Verify the two branch rewrites on the pinned MI_RIC donor offline."""

from hashlib import sha256
from pathlib import Path
from struct import pack, pack_into, unpack_from
import unittest
from unittest.mock import patch

import stage_r30_ric as ric


def branch_target(word, pc, bits, shift):
    immediate = (word >> shift) & ((1 << bits) - 1)
    sign = 1 << (bits - 1)
    return pc + ((immediate ^ sign) - sign) * 4


class RicPatchTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.donor = ric.RIC_SOURCE.read_bytes()

    def test_pinned_donor_and_exact_rewrites(self):
        self.assertEqual(ric.BIN_PATH, 'bin/MI_RIC')
        self.assertEqual(ric.RIC_SOURCE, Path(__file__).resolve().parent /
                         'work/dsu/ric-reference/MI_RIC.a33')
        self.assertEqual(sha256(self.donor).hexdigest(),
                         '43a47fe834648d75ff482220dc8d51b967d19bf3e3c6a3faef6d95f200acfc93')
        patched = ric.patch_ric(self.donor)
        self.assertIsInstance(patched, bytes)
        expected = bytearray(self.donor)
        for address, original, replacement in ((0x3288, 0x14000042, 0x14000081),
                                               (0x32a8, 0xb4000680, 0xb4000e40)):
            self.assertEqual(unpack_from('<I', self.donor, address)[0], original)
            pack_into('<I', expected, address, replacement)
        self.assertEqual(patched, bytes(expected))

    def test_branch_flow_and_destinations(self):
        patched = ric.patch_ric(self.donor)

        def word(pc):
            return unpack_from('<I', patched, pc)[0]

        # A successful fopen enters the original fgets and its parsing loop.
        self.assertEqual(word(0x3270) & 0xff00001f, 0xb5000000)  # cbnz x0
        self.assertEqual(branch_target(word(0x3270), 0x3270, 19, 5), 0x3298)
        self.assertEqual(branch_target(word(0x3374), 0x3374, 26, 0), 0x328c)
        self.assertEqual(word(0x3288) & 0xfc000000, 0x14000000)  # b
        self.assertEqual(branch_target(word(0x3288), 0x3288, 26, 0), 0x348c)
        self.assertEqual(word(0x32a8) & 0xff00001f, 0xb4000000)  # cbz x0
        self.assertEqual(branch_target(word(0x32a8), 0x32a8, 19, 5), 0x3470)
        self.assertEqual(unpack_from('<5I', patched, 0x3470), (
            0xaa1903e0, 0xf802227f, 0xb802a27f, 0x9400010f, 0xaa1303e0,
        ))  # FILE argument, secondary counter zeroing, fclose, writer argument.
        for pc, target in ((0x347c, 0x38b8), (0x3484, 0x20f8), (0x3490, 0x3840)):
            self.assertEqual(word(pc) & 0xfc000000, 0x94000000)  # bl
            self.assertEqual(branch_target(word(pc), pc, 26, 0), target)
        self.assertEqual(word(0x348c), 0x5281c200)  # mov w0, #3600
        self.assertEqual(branch_target(word(0x349c), 0x349c, 14, 5), 0x31f4)

    def test_full_digest_rejects_mismatched_inputs(self):
        mismatches = {
            'unrelated data': b'not an ELF',
            'truncated': self.donor[:-1],
            'outside instruction windows': self.donor[:-1] + bytes([self.donor[-1] ^ 1]),
            'already patched': ric.patch_ric(self.donor),
        }
        for name, data in mismatches.items():
            with self.subTest(name=name), self.assertRaisesRegex(ValueError, 'SHA-256'):
                ric.patch_ric(data)

    def assert_rejected_after_digest_check(self, data, error):
        # Repin a mutated fixture to exercise validation after the full digest gate.
        with patch.object(ric, '_SOURCE_SHA256', sha256(data).hexdigest()):
            with self.assertRaisesRegex(ValueError, error):
                ric.patch_ric(data)

    def test_rejects_wrong_elf_or_executable_mapping(self):
        # The executable PT_LOAD is program header 3 (64-byte header, 56-byte entries).
        rx_phdr = 64 + 3 * 56
        for address, replacement, error in (
            (4, b'\x01', 'ELF64'),
            (18, pack('<H', 62), 'AArch64'),
            (32, pack('<Q', len(self.donor)), 'program header table'),
            (rx_phdr + 4, pack('<I', 4), 'executable ELF mapping'),
            (rx_phdr + 8, pack('<Q', 0x1000), 'file-to-VA mapping'),
            (rx_phdr + 32, pack('<Q', 0x1400), 'executable ELF mapping'),
        ):
            with self.subTest(address=hex(address)):
                mutated = bytearray(self.donor)
                mutated[address:address + len(replacement)] = replacement
                self.assert_rejected_after_digest_check(bytes(mutated), error)

    def test_rejects_mismatched_branch_context_or_destination(self):
        for address in (0x3284, 0x3288, 0x32a4, 0x32a8, 0x3474, 0x348c):
            with self.subTest(address=hex(address)):
                mutated = bytearray(self.donor)
                mutated[address] ^= 1
                self.assert_rejected_after_digest_check(bytes(mutated), f'instruction at {address:#x}')


if __name__ == '__main__':
    unittest.main()
