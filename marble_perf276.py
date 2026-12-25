"""Lunaris 5.10.276 vendor integration for the r63 systemhook DSU."""
from hashlib import sha256

EARLY = 'bin/init.oplus.nandswap.sh'
LATE = 'bin/init.kernel.post_boot.sh'
SOC = tuple(f'bin/init.kernel.post_boot-{soc}.sh' for soc in ('cape', 'diwali', 'taro'))
FILES = ('build.prop', EARLY, LATE, *SOC)


def patch(path, data):
    text = data.decode()
    if path == 'build.prop':
        text = text.replace('debug.sf.latch_unsignaled=1\n', 'debug.sf.latch_unsignaled=0\n')
        text = text.replace('debug.sf.auto_latch_unsignaled=0\n', 'debug.sf.auto_latch_unsignaled=1\n')
        text = text.replace('debug.sf.disable_client_composition_cache=1\n', 'debug.sf.disable_client_composition_cache=0\n')
    elif path in (EARLY, LATE):
        # Both Android boot and charger mode use the same Lunaris policy.
        setup = '''[ "$(cat /sys/block/zram0/initstate)" = 0 ] || return 0
read -r key ram_kb unit < /proc/meminfo
[ "$key" = MemTotal: ] || return 1
size_mb=$(( (ram_kb / 1048576 + 1) * 512 ))
[ "$size_mb" -le 4096 ] || size_mb=4096
echo lz4 > /sys/block/zram0/comp_algorithm || return 1
echo "${size_mb}M" > /sys/block/zram0/disksize || return 1
mkswap /dev/block/zram0 && swapon /dev/block/zram0 -p 32758
'''
        if path == EARLY:
            text = '#!/system/bin/sh\n' + setup.replace('return ', 'exit ')
        else:
            start = text.index('function configure_zram_parameters() {')
            end = text.index('function configure_read_ahead_kb_values()')
            text = text[:start] + 'function configure_zram_parameters() {\n' + setup + '}\n\n' + text[end:]
    elif path in SOC:
        owned = tuple(f' > /dev/cpuset/{group}/cpus' for group in ('background', 'system-background', 'foreground', 'top-app'))
        text = ''.join(line for line in text.splitlines(True) if not line.rstrip().endswith(owned))
    if text.encode() == data:
        raise ValueError(path)
    return text.encode()

ORIGINAL = {'bin/init.kernel.post_boot-cape.sh': '8f1d1262315de675ea5fc2e8d4ba86139d60ac5099b11f0ee05724e37979458e',
 'bin/init.kernel.post_boot-diwali.sh': '070427ecce29f446eed9bff9743ebb6a822522f2ffcb7a65a62b16d465145997',
 'bin/init.kernel.post_boot-taro.sh': 'dcf027357ac1f04abb38c310d8f9bb7ce21eede70793fee6ea6c9c3dd135ea47',
 'bin/init.kernel.post_boot.sh': '7f47d8cbfe7a80b1b0cbc5451306cea79faa8468f90336cd4c033f5694c55aa3',
 'bin/init.oplus.nandswap.sh': '3027a4a0bc9ca223583ee65ed41160c12078f514cc8e3bafb5bc8bb3b63d3370',
 'build.prop': 'a2af4a0a2ecc8778b3b03488b617cad22f78e777f90600b5e87e041f996eaf10'}

TARGET = {'bin/init.kernel.post_boot-cape.sh': 'b52bc2f5d57473e4be29867bb87a84c6d7cb72f6ad328a7a44f2bc9d8ac9e1f5',
 'bin/init.kernel.post_boot-diwali.sh': '11d9e3d12778f4c1c7a5bb458645459a0c9d80b89ca507b3660dc76f33b93104',
 'bin/init.kernel.post_boot-taro.sh': '81e05412f94bba7c892332fbc1e6fe779763171d35ccc67f2f64035e6312db5f',
 'bin/init.kernel.post_boot.sh': '2d0a7ff6468e5e02efd6c6ed2e9c3125e359eb6768431f3a2eeceff9abec0858',
 'bin/init.oplus.nandswap.sh': 'e927777d6afb3351be791fa358ec99ff0f7701948c68c54d25199ebae21e0d37',
 'build.prop': '6239c368be3b802f985d7b94060a236b317b4aca01bc71d1f67a3cc1620fdc94'}
