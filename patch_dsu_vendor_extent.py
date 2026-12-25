"""Change the Zygote property in the verified A3.3 vendor EROFS LZ4 extent."""
import ctypes as c
import hashlib
from pathlib import Path
import shutil

ROOT = Path(__file__).resolve().parent
SOURCE = ROOT / 'work/base/vendor.img'
OUTPUT = ROOT / 'work/dsu/r3/vendor.img'
OFFSET = 4096
BLOCK_BYTES = 4096
EXTENT_BYTES = 9017  # dump.erofs --path=/build.prop -e on the pinned source image
SOURCE_DIGEST = '263ce9ffc49b7e57da700ea17ba68d3421e83f249a6a815199fe48e8b80e31a0'
OLD = b'\nro.zygote=zygote64_32\n'
NEW = b'\nro.zygote=zygote64   \n'


def main():
    lz4 = c.CDLL('liblz4.so.1')
    lz4.LZ4_decompress_safe_partial.argtypes = [c.c_char_p, c.c_char_p, c.c_int, c.c_int, c.c_int]
    lz4.LZ4_compress_HC.argtypes = [c.c_char_p, c.c_char_p, c.c_int, c.c_int, c.c_int]

    def inflate(block):
        data = block.lstrip(b'\0')
        decoded = c.create_string_buffer(EXTENT_BYTES)
        length = lz4.LZ4_decompress_safe_partial(data, decoded, len(data), EXTENT_BYTES, EXTENT_BYTES)
        if length != EXTENT_BYTES:
            raise ValueError('Unexpected decompressed extent size')
        return decoded.raw

    with SOURCE.open('rb') as original:
        if hashlib.file_digest(original, 'sha256').hexdigest() != SOURCE_DIGEST:
            raise ValueError('Unexpected input vendor image')
        original.seek(1024)
        sb = original.read(128)
        if sb[:4] != bytes.fromhex('e2e1f5e0') or sb[12] != 12 or int.from_bytes(sb[80:84], 'little') != 1:
            raise ValueError('Expected 4 KiB EROFS with LZ4 zero padding')
        original.seek(OFFSET)
        content = inflate(original.read(BLOCK_BYTES))
        if content.count(OLD) != 1:
            raise ValueError('Unexpected Zygote property in the first extent')
        patched = content.replace(OLD, NEW, 1)
        encoded = c.create_string_buffer(BLOCK_BYTES)
        length = lz4.LZ4_compress_HC(patched, encoded, len(patched), BLOCK_BYTES, 12)
        if length <= 0:
            raise ValueError('The modified extent does not fit')
        block = encoded.raw[:length].rjust(BLOCK_BYTES, b'\0')
        if inflate(block) != patched:
            raise ValueError('Extent readback failed')
        temporary = OUTPUT.with_suffix('.extent.partial')
        original.seek(0)
        with temporary.open('w+b') as target:
            shutil.copyfileobj(original, target, 8 << 20)
            target.seek(OFFSET)
            target.write(block)
        temporary.replace(OUTPUT)
        print('Changed one 4096-byte EROFS extent')


if __name__ == '__main__':
    main()
