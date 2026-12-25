"""Verify the unmodified host boot, modules and DSU display consumers. --adb only reads."""
import argparse
import gzip
from hashlib import sha256
from pathlib import Path
import struct
import subprocess
from tempfile import TemporaryDirectory

from extract_ota import fields, extract_image
from marble_image import Image
import marble_r66 as current

RELEASE = '5.10.276-gki-gd67a31254786'
HOST = Path('/mnt/e/MIO-KITCHEN-PREVIEW-5.0.2-WIN/lunaris')
BOOT = '3eee079fa3671abac056262091d1a8885c08c7a267da7beef6f22c3bcf8e037e'
DLKM = '53dc71d964081a1c241e76877d2242a0a0251d123455eacfb2e25c8adee0a7d4'


def offline(base=current.OUT):
    boot = (HOST / 'boot.img').read_bytes()
    if sha256(boot).hexdigest() != BOOT:
        raise ValueError('Unexpected boot')
    kernel = boot[4096:4096 + struct.unpack_from('<I', boot, 8)[0]]
    if b'Linux version ' + RELEASE.encode() + b' ' not in kernel:
        raise ValueError('Kernel release mismatch')
    pos = kernel.index(b'IKCFG_ST') + 8
    config = gzip.decompress(kernel[pos:kernel.index(b'IKCFG_ED', pos)]).decode().splitlines()
    for option in ('LRU_GEN=y', 'LRU_GEN_ENABLED=y', 'PSI=y', 'ENERGY_MODEL=y', 'UCLAMP_TASK=y',
                   'CPU_FREQ_DEFAULT_GOV_SCHEDUTIL=y', 'ZRAM=m', 'ZSMALLOC=m', 'SCHED_WALT=m', 'CRYPTO_LZ4=y'):
        if 'CONFIG_' + option not in config:
            raise ValueError(option)
    print(RELEASE, BOOT, 'MGLRU, PSI, uclamp, schedutil and LZ4 verified')
    with (HOST / 'payload.bin').open('rb') as f, TemporaryDirectory() as temp:
        magic, version, size, signature = struct.unpack('>4sQQI', f.read(24))
        if (magic, version) != (b'CrAU', 2):
            raise ValueError('Wrong payload')
        manifest = fields(f.read(size))
        parts = {p[1][0]: p for p in map(fields, manifest[13])}
        for name, pin in [(b'boot', BOOT), (b'vendor_dlkm', DLKM)]:
            if fields(parts[name][7][0])[2][0].hex() != pin:
                raise ValueError(name)
        image = Path(temp) / 'vendor_dlkm.img'
        extract_image(f, f.tell() + signature, parts[b'vendor_dlkm'], image, manifest.get(3, [4096])[0])
        for name in ('zsmalloc', 'zram', 'sched-walt', 'msm_drm', 'msm_kgsl'):
            module = Path(temp) / (name + '.ko')
            subprocess.run(['debugfs', '-R', f'dump /lib/modules/{module.name} {module}', image], check=True)
            version = subprocess.check_output(['modinfo', '-F', 'vermagic', module], text=True).split()[0]
            if version != RELEASE:
                raise ValueError(name)
            print(module.name, version, sha256(module.read_bytes()).hexdigest())
    sf = Image(base).dump('system/bin/surfaceflinger')
    hwc = Image(base, 'vendor').dump('bin/hw/vendor.qti.hardware.display.composer-service')
    for key in (b'debug.sf.auto_latch_unsignaled', b'debug.sf.latch_unsignaled', b'debug.sf.disable_client_composition_cache'):
        if key not in sf:
            raise ValueError(key)
    if b'vendor.display.enable_optimize_refresh' not in hwc:
        raise ValueError('Unknown HWC')
    print('SurfaceFlinger and QTI composer identified')


def live(port, serial):
    from marble_se276 import SERVICE, HONOR, XIAOMI_SE
    from marble_perf276 import EARLY, TARGET as PERF_TARGET
    adb = ['adb', '-P', str(port), '-s', serial, 'shell']
    if subprocess.check_output(adb + ['uname -r'], text=True).strip() != RELEASE:
        raise ValueError('Not the expected 5.10.276 host')
    import marble_idle276 as idle
    import marble_repair276 as repair
    import marble_data276 as data
    import marble_honor276 as honor
    import marble_r64 as r64
    import marble_about_r64 as about64
    import marble_r65 as r65
    import marble_about_r65 as about65
    import marble_about_r66 as about66
    paths = ['/' + SERVICE, '/vendor/' + EARLY, '/' + idle.SCRIPT]
    hashes = subprocess.check_output(adb + ['sha256sum', *paths], text=True).splitlines()
    service, setup, script = [line.split()[0] for line in hashes]
    trial = {(HONOR, idle.SOURCE): 'r63-perf276', (XIAOMI_SE, idle.SOURCE): 'r63-mi-se276',
             (XIAOMI_SE, idle.TARGET): 'r63-idle276',
             (XIAOMI_SE, repair.PINS[idle.SCRIPT]): 'r63-repair276',
             (XIAOMI_SE, data.PINS[idle.SCRIPT]): 'r63-data276',
             (XIAOMI_SE, r64.PINS[idle.SCRIPT]): r64.RELEASE,
             (XIAOMI_SE, r65.PINS[idle.SCRIPT]): r65.RELEASE,
             (XIAOMI_SE, current.PINS[idle.SCRIPT]): current.RELEASE}.get((service, script))
    if setup != PERF_TARGET[EARLY] or not trial:
        raise ValueError('Unknown 5.10.276 trial')
    if trial in ('r63-repair276', 'r63-data276', r64.RELEASE, r65.RELEASE, current.RELEASE):
        expected = {p: repair.PINS[p] for p in repair.FILES}
        if trial == 'r63-repair276':
            rc = subprocess.check_output(adb + ['sha256sum', '/vendor/' + honor.RC], text=True).split()[0]
            if rc == honor.PINS[honor.RC]:
                trial = 'r63-honor276'
            elif rc != honor.SOURCE[honor.RC]:
                raise ValueError('Unknown vendor scheduler')
        if trial != 'r63-repair276':
            expected.update({'vendor/' + p: pin for p, pin in honor.PINS.items()})
        if trial == 'r63-data276':
            expected[data.RC] = data.PINS[data.RC]
        if trial in (r64.RELEASE, r65.RELEASE, current.RELEASE):
            version, about = {
                r64.RELEASE: (r64, about64),
                r65.RELEASE: (r65, about65),
                current.RELEASE: (current, about66),
            }[trial]
            expected.update(version.PINS)
            expected['vendor/build.prop'] = version.VENDOR['build.prop']
            expected['product/' + about.PATH] = about.TARGET
        files = ['/' + path for path in expected]
        proc = subprocess.run(adb + ['sha256sum', *files], text=True, capture_output=True)
        got = {}
        for line in proc.stdout.splitlines():
            parts = line.split(None, 1)
            if len(parts) == 2 and parts[1].startswith('/'):
                got[parts[1][1:]] = parts[0]
        denied = []
        for path, pin in expected.items():
            if path in got:
                if got[path] != pin:
                    raise ValueError('Trial modules differ from release: ' + path)
            elif f'/{path}: Permission denied' in proc.stderr:
                denied.append('/' + path)
            else:
                raise ValueError('Failed to hash live module: ' + path)
        if denied:
            print('Non-root shell skipped unreadable paths:', ', '.join(denied), flush=True)
        subprocess.run(adb + ['test ! -e /product/' + repair.PAIR], check=True)
    print(trial, flush=True)
    subprocess.run(adb + ['''
getprop ro.product.device
getprop ro.boot.hardware.sku
getprop init.svc.vendor.qti.hardware.display.composer
getprop init.svc.kernel-post-boot
getprop init.svc.marble_refresh_sync
getprop debug.tracing.screen_state
cat /proc/sys/vm/swappiness /proc/sys/vm/page-cluster /proc/sys/vm/watermark_scale_factor
cat /sys/devices/system/cpu/cpuidle/current_governor_ro
for f in /sys/devices/system/cpu/cpufreq/policy*/scaling_governor; do echo "$f $(cat "$f")"; done
grep -E '^(pswpin|pswpout|pgmajfault|allocstall[^ ]*|workingset_refault[^ ]*) ' /proc/vmstat
getprop debug.sf.auto_latch_unsignaled
getprop debug.sf.disable_client_composition_cache
cat /proc/swaps /sys/block/zram0/comp_algorithm /sys/block/zram0/mm_stat /sys/kernel/mm/lru_gen/enabled
cat /proc/pressure/memory
grep -E '^(zram|zsmalloc|sched_walt|msm_drm|msm_kgsl) ' /proc/modules | cut -d' ' -f1
for g in background system-background foreground top-app graphics; do echo "$g $(cat /dev/cpuset/$g/cpus)"; done
pm list features | grep android.hardware.se.omapi
pm path com.android.se
pm path com.miui.tsmclient
pm path com.mipay.wallet
dumpsys package com.miui.tsmclient | grep -F 'com.miui.permission.ACCESS_ESE: granted='
service check nfc
service check secure_element
getenforce
'''], check=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser()
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--adb', metavar='SERIAL')
    source.add_argument('--image', type=Path, default=current.OUT)
    parser.add_argument('--port', type=int, default=5037)
    args = parser.parse_args()
    live(args.port, args.adb) if args.adb else offline(args.image)
