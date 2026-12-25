"""Update services-magic.jar in the pinned r3 system image without changing its layout."""
import ctypes as c
import hashlib
import json
from pathlib import Path
import re
import shutil

ROOT = Path(__file__).resolve().parent
WORK = ROOT / 'work/dsu/r4'
SOURCE = ROOT / 'work/slim/system.img'
OUTPUT = WORK / 'system.img'
PATTERN = re.compile(r'^\s*\d+:\s*(\d+)\.\.\s*(\d+)\s*\|\s*\d+\s*:\s*(\d+)\.\.\s*(\d+)\s*\|\s*\d+', re.M)


def main():
    a = (WORK / 'services-magic.jar').read_bytes()
    b = (WORK / 'services-magic.patched.jar').read_bytes()
    if len(a) != len(b):
        raise ValueError('JAR size changed')
    expected = json.loads((ROOT / 'work/slim/assembled-bridge/verification.json').read_text())['partitions']['system_a']['sha256']
    patches = {}
    covered = 0
    lz4 = c.CDLL('liblz4.so.1')
    lz4.LZ4_decompress_safe_partial.argtypes = [c.c_char_p,c.c_char_p,c.c_int,c.c_int,c.c_int]
    lz4.LZ4_compress_HC.argtypes = [c.c_char_p,c.c_char_p,c.c_int,c.c_int,c.c_int]

    def inflate(encoded, size):
        data = encoded.lstrip(b'\0')
        out = c.create_string_buffer(size)
        length = lz4.LZ4_decompress_safe_partial(data,out,len(data),size,size)
        return out.raw if length == size else None

    with SOURCE.open('rb') as image:
        if hashlib.file_digest(image, 'sha256').hexdigest() != expected:
            raise ValueError('Unexpected system image')
        for extent in PATTERN.finditer((WORK/'jar-extents.txt').read_text()):
            start, end, offset, end_offset = map(int,extent.groups())
            old, new = a[start:end],b[start:end]
            if old == new:
                continue
            covered += sum(x != y for x,y in zip(old,new))
            image.seek(offset)
            size = end_offset-offset
            data = image.read(size)
            if data[:len(old)] == old:
                output = new + data[len(old):]
            else:
                if inflate(data,len(old)) != old:
                    raise ValueError(f'Unrecognized EROFS extent at {offset}')
                compressed = c.create_string_buffer(size)
                length = lz4.LZ4_compress_HC(new,compressed,len(new),size,12)
                if length <= 0:
                    raise ValueError(f'Updated compressed extent at {offset} exceeds {size} bytes')
                output = compressed.raw[:length].rjust(size,b'\0')
                if inflate(output,len(new)) != new:
                    raise ValueError(f'Compressed extent no longer decodes at {offset}')
            if offset in patches or len(output) != size:
                raise ValueError('Unexpected EROFS extent layout')
            patches[offset] = output
    if covered != sum(x != y for x,y in zip(a,b)) or not patches:
        raise ValueError('The extents do not cover all JAR changes')
    tmp = OUTPUT.with_suffix('.extent.partial')
    shutil.copyfile(SOURCE,tmp)
    with tmp.open('r+b') as stream:
        for offset,data in sorted(patches.items()):
            stream.seek(offset)
            stream.write(data)
    tmp.replace(OUTPUT)
    (WORK/'changed-extents.json').write_text(json.dumps({offset:len(data) for offset,data in sorted(patches.items())}, indent=2)+'\n')
    print(f'Updated {len(patches)} EROFS extents',flush=True)


if __name__ == '__main__':
    main()
