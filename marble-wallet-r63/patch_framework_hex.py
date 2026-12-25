"""Author: 烁云辉霞. Redirect only the framework's two HexEncoding references.

The equal-length replacement fits the existing string-data allocation. String and type
ordering are checked before writing; section offsets and method instructions do
not change. No signature or permission code is modified.
"""
import hashlib
import json
from pathlib import Path
import struct
import sys
import zipfile
import zlib

source, output = map(Path, sys.argv[1:3])
with zipfile.ZipFile(source) as archive:
    data = bytearray(archive.read("classes.dex"))
old = "Llibcore/util/HexEncoding;"
new = "Llibcore/util/HexCompatV2;"
strings = []
offsets = []
string_count, string_table, type_count, type_table = struct.unpack_from("<IIII", data, 56)
for index in range(string_count):
    offset = struct.unpack_from("<I", data, string_table + 4 * index)[0]
    cursor = offset
    while data[cursor] & 128:
        cursor += 1
    cursor += 1
    end = data.index(0, cursor)
    strings.append(bytes(data[cursor:end]).decode("utf-8", errors="replace"))
    offsets.append((offset, cursor, end))
if strings.count(old) != 1 or new in strings:
    raise ValueError("Unexpected source type descriptors")
index = strings.index(old)
if not strings[index - 1] < new < strings[index + 1]:
    raise ValueError("Replacement would violate the DEX string ordering")
types = [strings[struct.unpack_from("<I", data, type_table + 4 * i)[0]] for i in range(type_count)]
method_count, method_table = struct.unpack_from("<II", data, 88)
_, prototype_table = struct.unpack_from("<II", data, 72)
references = set()
for method in range(method_count):
    owner, prototype, name = struct.unpack_from("<HHI", data, method_table + 8 * method)
    if types[owner] != old:
        continue
    _, returns, parameters = struct.unpack_from("<III", data, prototype_table + 12 * prototype)
    arguments = [] if not parameters else [
        types[struct.unpack_from("<H", data, parameters + 4 + 2 * i)[0]]
        for i in range(struct.unpack_from("<I", data, parameters)[0])
    ]
    references.add((strings[name], tuple(arguments), types[returns]))
expected = {
    ("encodeToString", ("[B",), "Ljava/lang/String;"),
    ("encodeToString", ("[B", "Z"), "Ljava/lang/String;"),
}
if references != expected:
    raise ValueError("Framework references an unsupported HexEncoding API")
start, payload, end = offsets[index]
encoded = new.encode("ascii")
if payload != start + 1 or len(old) >= 128 or len(encoded) != end - payload:
    raise ValueError("Unexpected DEX string allocation")
before = hashlib.sha256(data).hexdigest()
data[start] = len(encoded)
data[payload:end + 1] = encoded + b"\0"
data[12:32] = hashlib.sha1(data[32:]).digest()
struct.pack_into("<I", data, 8, zlib.adler32(data[12:]) & 0xffffffff)
output.parent.mkdir(parents=True, exist_ok=True)
output.write_bytes(data)
output.with_suffix(".json").write_text(json.dumps({
    "author": "烁云辉霞", "source": str(source),
    "source_dex_sha256": before, "patched_dex_sha256": hashlib.sha256(data).hexdigest(),
    "replacement": {old: new}, "verified_api_count": len(references)
}, ensure_ascii=False, indent=2), encoding="utf-8")
print("PASS: framework hex adapter; section layout preserved; two API signatures verified")
