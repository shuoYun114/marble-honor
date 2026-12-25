"""按 marble 现场频点修正 CPU 耗电估算；不改调频策略和电池容量。"""

from xml.etree import ElementTree as ET

from stage_r45_system import _check_source


PATH = 'product_h/etc/xml/power_profile.xml'
SOURCE = '9be41ed16ecb9414d428e4b6f523f3bb1c3e9373dc179cf73b65e9ce30f4c3bd'
TARGET = '785db7205afcf97aeedee433f956bbe19a6edbb415f061edf1075df459c93261'

# 频点取自 r45 的 batterystats_top.txt，电流按同簇 FrameworksResTarget_Vendor.apk
# 的相邻频点做线性插值，四舍五入到 mA，超出覆盖范围时沿用端点。非实测电流。
ARRAYS = {
    'cpu.clusters.cores': (4, 3, 1),
    'cpu.core_speeds.cluster0': (300000, 441600, 556800, 691200, 806400, 940800, 1056000,
                                 1132800, 1228800, 1324800, 1440000, 1555200, 1670400, 1804800),
    'cpu.core_power.cluster0': (5, 7, 10, 15, 19, 22, 25, 28, 32, 38, 41, 51, 57, 65),
    'cpu.core_speeds.cluster1': (633600, 768000, 883200, 998400, 1113600, 1209600, 1324800,
                                 1440000, 1555200, 1651200, 1766400, 1881600, 1996800,
                                 2112000, 2227200, 2342400, 2496000),
    'cpu.core_power.cluster1': (33, 42, 51, 59, 70, 75, 88, 101, 122, 130, 151, 181, 207, 233, 278, 314, 335),
    'cpu.core_speeds.cluster2': (787200, 921600, 1036800, 1171200, 1286400, 1401600, 1536000,
                                 1651200, 1766400, 1881600, 1996800, 2131200, 2246400,
                                 2361600, 2476800, 2592000, 2707200, 2822400, 2918400),
    'cpu.core_power.cluster2': (86, 95, 107, 127, 142, 158, 176, 196, 215, 244, 278, 319, 368,
                                414, 467, 532, 604, 684, 686),
}


def patch_profile(content: bytes) -> bytes:
    _check_source(content, SOURCE, PATH)
    # 只替换数组内部，保留其他项、注释和原始换行。
    for name, values in ARRAYS.items():
        tag = f'<array name="{name}">'.encode()
        start = content.index(tag) + len(tag)
        end = content.index(b'</array>', start)
        rows = b''.join(f'    <value>{v}</value>\n'.encode() for v in values)
        content = content[:start] + b'\n' + rows + b'  ' + content[end:]
    ET.fromstring(content)
    _check_source(content, TARGET, PATH)
    return content


PATCHES = {PATH: (SOURCE, TARGET, patch_profile)}
