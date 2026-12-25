"""Patch the pinned A3.3 MI_RIC executable's invalid FILE handling."""

from hashlib import sha256
from pathlib import Path
from struct import Struct

BIN_PATH = 'bin/MI_RIC'
RIC_SOURCE = Path(__file__).resolve().parent / 'work/dsu/ric-reference/MI_RIC.a33'
_SOURCE_SHA256 = '43a47fe834648d75ff482220dc8d51b967d19bf3e3c6a3faef6d95f200acfc93'

_ELF_HEADER = Struct('<16sHHIQQ12xHHH6x')
_PROGRAM_HEADER = Struct('<IIQQ8xQQ8x')
_WORD = Struct('<I')

# Virtual addresses and original words from mi-ric-run-disassembly.txt.
_CODE_WINDOWS = {
    # fopen, null check, failure logging, and the first fgets and its EOF branch.
    0x3268: (
        0x9400017c, 0xaa0003f9, 0xb5000140, 0xb0ffffe0, 0x912f4000, 0x94000153,
        0xf801627f, 0xb801e27f, 0x14000042, 0x790083ff, 0xad0103e0, 0x3d8007e0,
        0x910043e0, 0x52800641, 0xaa1903e2, 0x94000191, 0xb4000680, 0xa94127e8,
    ),
    # First loop's back edge and the old close-then-read path.
    0x3374: (
        0x17ffffc6, 0xaa1903e0, 0x9400014f, 0x14000004, 0x790083ff, 0xad0103e0,
        0x3d8007e0, 0x910043e0, 0x52800641, 0xaa1903e2, 0x94000153, 0xb4000680,
    ),
    # Secondary counter zeroing, single close, writer, and hourly retry.
    0x3470: (
        0xaa1903e0, 0xf802227f, 0xb802a27f, 0x9400010f, 0xaa1303e0, 0x97fffb1d,
        0x37f801e0, 0x5281c200, 0x940000ec, 0xaa1303e0, 0x97fffb46, 0x36ffeac0,
    ),
}
_BRANCH_PATCHES = {
    0x3288: 0x14000081,  # b 0x348c: skip the writer and sleep before retrying.
    0x32a8: 0xb4000e40,  # cbz x0, 0x3470: close once, then write parsed counters.
}


def _validate_executable_mapping(data: bytes) -> None:
    if len(data) < _ELF_HEADER.size:
        raise ValueError('MI_RIC: truncated ELF header')
    ident, kind, machine, version, entry, phoff, ehsize, phentsize, phnum = (
        _ELF_HEADER.unpack_from(data)
    )
    # The donor is an ELF64 little-endian AArch64 PIE (ET_DYN).
    if ident[:7] != b'\x7fELF\x02\x01\x01' or (kind, machine, version) != (3, 183, 1):
        raise ValueError('MI_RIC: expected an ELF64 little-endian AArch64 PIE')
    phend = phoff + phentsize * phnum
    if (ehsize != _ELF_HEADER.size or phoff < ehsize or phentsize != _PROGRAM_HEADER.size
            or not phnum or phend > len(data)):
        raise ValueError('MI_RIC: invalid ELF program header table')

    # Verify the entry point and checked instructions share a file-backed executable
    # PT_LOAD whose virtual addresses are also their file offsets.
    start = min(entry, min(_CODE_WINDOWS))
    end = max(entry + 4, max(va + 4 * len(words) for va, words in _CODE_WINDOWS.items()))
    mappings = []
    for p_type, flags, offset, va, filesz, memsz in _PROGRAM_HEADER.iter_unpack(data[phoff:phend]):
        if p_type == 1 and flags & 1 and va <= start and end <= va + filesz:
            mappings.append((offset, va, filesz, memsz))
    if len(mappings) != 1:
        raise ValueError('MI_RIC: expected one file-backed executable ELF mapping')
    offset, va, filesz, memsz = mappings[0]
    if offset != va or filesz > memsz or offset + filesz > len(data):
        raise ValueError('MI_RIC: invalid executable ELF file-to-VA mapping')


def patch_ric(data: bytes) -> bytes:
    """Return the donor with two branch rewrites after validating the entire input."""
    digest = sha256(data).hexdigest()
    if digest != _SOURCE_SHA256:
        raise ValueError(f'MI_RIC: SHA-256 {digest} does not match {_SOURCE_SHA256}')
    _validate_executable_mapping(data)
    for start, words in _CODE_WINDOWS.items():
        for index, expected in enumerate(words):
            address = start + index * _WORD.size
            actual, = _WORD.unpack_from(data, address)
            if actual != expected:
                raise ValueError(f'MI_RIC: instruction at {address:#x} is {actual:#010x}, '
                                 f'expected {expected:#010x}')

    patched = bytearray(data)
    for address, word in _BRANCH_PATCHES.items():
        _WORD.pack_into(patched, address, word)
    return bytes(patched)
