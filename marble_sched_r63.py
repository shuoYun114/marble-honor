"""Wave 3B scheduling/property patches with pinned inputs and outputs.

Preserve the r63 boot-completed cpuset snapshot and add narrowly scoped
ODM/system build.prop and framework SubscriptionManager logging adjustments
with explicit duplicate/incompatible guards.
"""
from hashlib import sha1
from pathlib import Path
from struct import pack_into
import subprocess
from tempfile import TemporaryDirectory
from zlib import adler32

import marble_framework_r62 as framework_r62
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source, _replace_once

# r59-connect vendor/etc/init/init.oddo.rc -> r63 boot cpuset snapshot.
PATH = 'etc/init/init.oddo.rc'
SOURCE = '5d28776830a74fd19c51aebcff56218db477ff1194d02b5cd814f64264b4ad28'
TARGET = '45651b48ac6851debe91aeb5e71563897fecdcaa06192190860edc4382a788a9'

# 0-3 little, 4-6 big, 7 prime. Match the parents copied in HONOR init.rc.
MASKS = {
    'top-app': '0-7', 'boost': '0-7', 'vip': '0-7', 'graphics': '0-7',
    'foreground': '1-7', 'high-fg': '1-7', 'low-fg': '1-6', 'audio': '1-7',
    'restricted': '0-3', 'system-background': '1-5', 'background': '1-3', 'low-bg': '1-3',
}

# ODM /build.prop: keep performance_pro off so both performance switches are 0
# and init.oddo.rc selects the balanced thermal default (sconfig=0).
ODM_PROP_PATH = 'build.prop'
ODM_PROP_SOURCE = 'dc093f7dfe5ef98555949258b77b71bbe13777aa209cdcd3824cbea88019b212'
ODM_PROP_TARGET = '777e43c191109b68bb50b84767a5b9dcfc431544ca427d5433698e6ccc40acf2'

# system/system/build.prop after glass + region (r63 pre-bitmap pin).
# Add only the proven Java-only bitmap decode cache pair; no FAS/JPG/uniproxy
# switches and no refresh-script thermal/property writes.
SYSTEM_PROP_PATH = 'system/build.prop'
SYSTEM_PROP_SOURCE = 'fb29fef07677d3c42d6ab4abcd0808396358127fb0cc3ba235b0d561a3535b93'
SYSTEM_PROP_TARGET = 'db12531e007f82626989a405d31a18b184f2759bf059d471ef1749f7ed0f7515'
BITMAP_PROPERTIES = (
    (b'persist.sys.iaware.switch.BitmapDeocodeCache', b'true'),
    (b'persist.sys.iaware.size.BitmapDeocodeCache', b'4096'),
)
BITMAP_LINES = b''.join(key + b'=' + value + b'\n' for key, value in BITMAP_PROPERTIES)

# framework.jar:classes4.dex SubscriptionManager cache-hit recomputing logd silence.
# In-place NOP preserves all 7,541 class defs and 87,767 hiddenapi policy bits untouched.
FRAMEWORK_SOURCE = framework_r62.TARGETS[framework_r62.FRAMEWORK]
FRAMEWORK_CLASSES4_SOURCE = '6826521125b8cbd5bd485c3957c89a518418a212f522de70bef4424158293323'
FRAMEWORK_CLASSES4_TARGET = '5a9aeb74addff7fa3f6fcbda7199d72273ec8ec5a072be98924a0e795c350548'
FRAMEWORK_TARGET = '89b525ac2dd9431c4ef8e3393e9217c5e76f7a4bfb823217dbc0b9fe6d1c9984'
FRAMEWORK_TREE_TARGET = '61b77bbe9c42f4b141be3bb7d3c67809e598a458b534643d81b5118f44a92c66'
_RETURN_OBJECT_V0 = b'\x11\x00'
_SUBSCRIPTION_LOG_SITES = (
    (
        'SubscriptionManager$IntegerPropertyInvalidatedCache.query',
        0x236dca,
        bytes.fromhex(
            '2201a722701057ec01001b02e72801006e2062ec21000c0154426f2f6e2062ec21000c01'
            '1a02000d6e2062ec21000c016e2061ec01000c016e1070ec01000c01711003420100'
        ),
    ),
    (
        'SubscriptionManager$VoidPropertyInvalidatedCache.query',
        0x2370b2,
        bytes.fromhex(
            '2201a722701057ec01001b02e72801006e2062ec21000c015442742f6e2062ec21000c01'
            '1a02000d6e2062ec21000c016e2061ec01000c016e1070ec01000c01711003420100'
        ),
    ),
)


def _prop_matches(data, key):
    """Return active property matches as (line index, body, value) tuples."""
    matches = []
    for index, line in enumerate(data.splitlines(keepends=True)):
        stripped = line.strip()
        if not stripped or stripped.startswith(b'#'):
            continue
        body = line.rstrip(b'\r\n')
        name, sep, value = body.partition(b'=')
        if sep and name.strip() == key:
            matches.append((index, body, value.strip()))
    return matches


def patch(data):
    _check_source(data, SOURCE, PATH)
    start = data.index(b'    write /dev/cpuset/top-app/')
    end = data.index(b'    exec_background', start)
    writes = ''.join(f'    write /dev/cpuset/{group}/cpus {mask}\n' for group, mask in MASKS.items())
    return data[:start] + writes.encode() + data[end:]


def patch_odm_prop(data):
    """Disable performance_pro only when the companion switch is also off."""
    _check_source(data, ODM_PROP_SOURCE, ODM_PROP_PATH)
    expected = (
        (b'persist.sys.performance.enable', b'0'),
        (b'persist.sys.performance_pro.enable', b'1'),
    )
    matches = {}
    for key, value in expected:
        found = _prop_matches(data, key)
        if len(found) != 1:
            raise ValueError(f'{ODM_PROP_PATH} {key.decode()} expected once, got {len(found)}')
        index, body, actual = found[0]
        if actual != value or body != key + b'=' + value:
            raise ValueError(f'{ODM_PROP_PATH} {key.decode()} incompatible value {actual!r}')
        matches[key] = (index, body)
    lines = data.splitlines(keepends=True)
    target_key = b'persist.sys.performance_pro.enable'
    index, body = matches[target_key]
    ending = lines[index][len(body):]
    lines[index] = target_key + b'=0' + ending
    result = b''.join(lines)
    _check_source(result, ODM_PROP_TARGET, ODM_PROP_PATH)
    return result


def patch_system_prop(data):
    """Append the bounded bitmap cache properties before the footer once."""
    _check_source(data, SYSTEM_PROP_SOURCE, SYSTEM_PROP_PATH)
    for key, value in BITMAP_PROPERTIES:
        found = _prop_matches(data, key)
        if len(found) > 1:
            raise ValueError(f'{SYSTEM_PROP_PATH} duplicate {key.decode()} entries: {len(found)}')
        if found:
            _, body, actual = found[0]
            if body != key + b'=' + value:
                raise ValueError(f'{SYSTEM_PROP_PATH} incompatible {key.decode()} value {actual!r}')
            raise ValueError(f'{SYSTEM_PROP_PATH} already defines {key.decode()}')
    anchor = b'# end of file\n'
    if data.count(anchor) != 1 or not data.endswith(anchor):
        raise ValueError(f'{SYSTEM_PROP_PATH} footer anchor must appear once at EOF')
    result = _replace_once(data, anchor, BITMAP_LINES + anchor, SYSTEM_PROP_PATH)
    _check_source(result, SYSTEM_PROP_TARGET, SYSTEM_PROP_PATH)
    return result


def patch_framework_classes4(data):
    """Silence the two cache-hit SubscriptionManager.logd('recomputing ...') blocks in-place."""
    _check_source(data, FRAMEWORK_CLASSES4_SOURCE, 'framework/classes4.dex')
    patched = bytearray(data)
    for label, offset, expected in _SUBSCRIPTION_LOG_SITES:
        end = offset + len(expected)
        if patched[offset:end] != expected:
            raise ValueError(f'{label} bytecode mismatch at 0x{offset:x}')
        if patched[end:end + 2] != _RETURN_OBJECT_V0:
            raise ValueError(f'{label} missing return-object v0 at 0x{end:x}')
        patched[offset:end] = bytes(len(expected))
    patched[12:32] = sha1(patched[32:]).digest()
    pack_into('<I', patched, 8, adler32(patched[12:]))
    result = bytes(patched)
    _check_source(result, FRAMEWORK_CLASSES4_TARGET, 'framework/classes4.dex')
    with TemporaryDirectory() as tmp:
        dex_path = Path(tmp) / 'classes4.dex'
        dex_path.write_bytes(result)
        subprocess.run(['dexdump', '-c', dex_path], capture_output=True, check=True)
    return result


def patch_framework_jar(jar):
    """Apply the classes4.dex logd silence on top of r62 framework.jar and recompute fsv_meta."""
    _check_source(jar, FRAMEWORK_SOURCE, framework_r62.FRAMEWORK)
    result = replace_stored_dex(jar, 'classes4.dex', patch_framework_classes4)
    meta = metadata(result)
    _check_source(result, FRAMEWORK_TARGET, framework_r62.FRAMEWORK)
    _check_source(meta, FRAMEWORK_TREE_TARGET, framework_r62.FRAMEWORK + '.fsv_meta')
    return result, meta
