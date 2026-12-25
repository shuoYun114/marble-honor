"""从 r59-connect 重放 r63，验证或生成 DSU 和 Recovery 包。"""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import tempfile
from tempfile import TemporaryDirectory
import zipfile

import marble_debloat_r63 as debloat
import marble_hook_r63 as hook
import marble_sched_r63 as sched
import marble_wallet_r63 as wallet
import marble_region_r63 as region
import build_dsu
from build_marble_glass import BASE, ROOT, base_records, digest
import build_marble_r61 as r61
import inspect_marble_version as version
import marble_about_r63 as about
import marble_framework_r62 as framework
import marble_hwui_r62 as clock
import r46_erofs as erofs
from r46_jar import replace_stored_dex
from r47_sim import metadata

OUT = ROOT / 'r63-marble'
NAME = 'Marble_MagicOS11_DSU-r63-marble-trial.zip'
FLASHABLE_NAME = 'Marble_MagicOS11_Recovery-r63-marble.zip'
COLOROS_REF = Path('/home/syhx/Downloads/[Marble]_A7.0_ColorOS17.0.2_PLK110_17.0.2.301(CN01)_c888ca35.zip')
VENDOR_DLKM = Path('/mnt/e/AI/vanora/honor-marble/work/base/vendor_dlkm.img')
DLKM_SHA = 'dabed216ca39d19a7a522ae29a320beb197d981b09fe62adff4abebbdf151a30'
SUPER_SIZE = 9663676416
SPLIT_THRESHOLD = 5_000_000_000
REMOVED = r61.fan.REMOVED | debloat.REMOVED
ADDED = {part: {path: row['sha256'] for path, row in plan['files'].items()}
         for part, plan in wallet.plan().items() if plan['files']}
ADDED['system'].update({path: pin for path, (_, pin) in hook.FILES.items()})
DIRECTORIES = {
    'system': ('system/framework/marblehook', 'system/etc/marblehook',
               'system/etc/marblehook/modules.d', 'system/app/MiPayWallet',
               'system/app/MIUIXiaomiAccount', 'system/app/MINextpay', 'system/priv-app/SyhxMiuiTSM',
               'system/app/WalletCompat', str(Path(hook.SETTINGS_APK).parent),
               *(str(Path(path) / subdir)
                 for path in ('system/app/MiPayWallet', 'system/app/MINextpay', 'system/priv-app/SyhxMiuiTSM')
                 for subdir in ('lib', 'lib/arm64'))),
    'system_ext': ('app/miuisystem', 'priv-app/RtMiCloudSDK'),
}
PATCHES = framework.TARGETS | wallet.SERVICES_TARGETS | region.TARGETS | {
    clock.PATH: clock.TARGET, hook.APP_PROCESS64: hook.APP_PROCESS64_TARGET,
    sched.SYSTEM_PROP_PATH: sched.SYSTEM_PROP_TARGET,
    framework.FRAMEWORK: sched.FRAMEWORK_TARGET,
    framework.FRAMEWORK + '.fsv_meta': sched.FRAMEWORK_TREE_TARGET}
SYSTEM = r61.SYSTEM | PATCHES
SYSTEM_EXT = r61.SYSTEM_EXT.copy()
for part, changes in [('system', SYSTEM), ('system_ext', SYSTEM_EXT)]:
    changes.update(dict.fromkeys(DIRECTORIES[part]))
    changes.update(ADDED[part])
PRODUCT = r61.PRODUCT | {about.PATH: about.TARGET}
PLAN = {'product': (PRODUCT, 191, 193),
        'vendor': (r61.VENDOR | {sched.PATH: sched.TARGET}, 5097, 5097),
        'system_ext': (SYSTEM_EXT, 1480, 1485),
        'system': (SYSTEM, 34035, 33959),
        'odm': ({sched.ODM_PROP_PATH: sched.ODM_PROP_TARGET}, 304, 304)}


def expectation(before, part):
    if part == 'odm':
        expected = before.copy()
        node = before[sched.ODM_PROP_PATH]
        expected[sched.ODM_PROP_PATH] = (*node[:3], sched.ODM_PROP_TARGET, *node[4:])
        return expected
    expected = r61.expectation(before, part)
    if part == 'product':
        if about.PATH in before:
            raise ValueError('基线已有 r63 覆盖包')
        node = before[about.OLD]
        expected[about.PATH] = (*node[:3], about.TARGET, *node[4:])
    if part == 'system':
        for path in debloat.REMOVED:
            del expected[path]
        for path, pin in PATCHES.items():
            node = before[path]
            expected[path] = (*node[:3], pin, *node[4:])
    if part == 'vendor':
        node = before[sched.PATH]
        expected[sched.PATH] = (*node[:3], sched.TARGET, *node[4:])
    if part in ADDED:
        for path in DIRECTORIES[part]:
            expected[path] = expected[str(Path(path).parent)]
        for path, pin in ADDED[part].items():
            parent = expected[str(Path(path).parent)]
            expected[path] = (0o100644, *parent[1:3], pin, *parent[4:])
    return expected


def stage(image, scratch, candidate=None, *, extract_readback=False):
    part = image.stem
    changes, original, final = PLAN[part]
    tree = scratch / 'tree'
    nodes = erofs.extract(image, tree)
    before = erofs.fingerprints(nodes, tree)
    expected = expectation(before, part)
    if len(before) != original or len(expected) != final:
        raise ValueError(f'{part} 路径数量不符')
    if part == 'system':
        r61.glass.apply(tree)
        region.apply(tree, nodes)
        prop = tree / sched.SYSTEM_PROP_PATH
        prop_data = sched.patch_system_prop(prop.read_bytes())
        prop.write_bytes(prop_data)
        nodes[sched.SYSTEM_PROP_PATH] = nodes[sched.SYSTEM_PROP_PATH][0], len(prop_data)
        r61.fan.apply(tree, nodes)
        debloat.apply(tree, nodes)
        r61.services.apply(tree)
        r61.face.apply(tree)
        r61.hwui.apply(tree)
        clock.apply(tree)
        r61.touch.apply(tree)
        r61.brightness.apply_system(tree)
        r61.vendor.apply_policy(tree, r61.vendor.PLAT)
        framework.apply(tree)
        framework_path = framework.FRAMEWORK
        framework_meta = framework_path + '.fsv_meta'
        jar_data, meta_data = sched.patch_framework_jar((tree / framework_path).read_bytes())
        (tree / framework_path).write_bytes(jar_data)
        (tree / framework_meta).write_bytes(meta_data)
        nodes[framework_path] = nodes[framework_path][0], len(jar_data)
        nodes[framework_meta] = nodes[framework_meta][0], len(meta_data)
        services = tree / r61.services.SERVICES
        patched = replace_stored_dex(services.read_bytes(), 'classes3.dex', wallet.patch_scan)
        services.write_bytes(patched)
        (tree / r61.services.SERVICES_TREE).write_bytes(metadata(patched))
        hook.apply_system(tree, nodes)
        wallet.apply_system(tree, nodes)
        clock.verify((tree / clock.SYSTEMUI).read_bytes(), (tree / r61.face.JAR).read_bytes(),
                     (tree / r61.hwui.PATH).read_bytes())
    elif part == 'product':
        for path, template, data in ((r61.POSITION, r61.SYSUI_R42_PATH, r61.position_payload()),
                                     (about.PATH, about.OLD, about.payload())):
            with (tree / path).open('xb') as output:
                output.write(data)
            nodes[path] = nodes[template][0], len(data)
        r61.brightness.apply_product(tree)
    elif part == 'vendor':
        r61.vendor.apply(tree)
        rc = tree / sched.PATH
        rc.write_bytes(sched.patch(rc.read_bytes()))
    elif part == 'odm':
        prop = tree / sched.ODM_PROP_PATH
        data = sched.patch_odm_prop(prop.read_bytes())
        prop.write_bytes(data)
        nodes[sched.ODM_PROP_PATH] = nodes[sched.ODM_PROP_PATH][0], len(data)
    elif part == 'system_ext':
        r61.qtee.apply(tree)
        wallet.apply_system_ext(tree, nodes)
    else:
        raise ValueError(part)

    after = erofs.fingerprints(nodes, tree)
    if after != expected or {'.', *(str(p.relative_to(tree)) for p in tree.rglob('*'))} != set(expected):
        raise ValueError(f'{part} 解包树路径、文件摘要或元数据不符')
    delta = {k: v[3] for k, v in after.items() if v != before.get(k)}
    if delta != changes:
        raise ValueError(f'{part} 变化清单不符')
    if part == 'system':
        pins = tuple(after[p][3] for p in version.FILES + version.R63_FILES)
        if pins != version.R63 + version.R63_UPDATE_PINS:
            raise ValueError('版本识别文件组合不符')
        print(f'解包树与 r63-marble-data-nfc 的 {len(pins)} 项版本摘要一致')
    print(f'{part} 核对 {original} → {final} 条路径，修改或新增 {len(delta)} 项', flush=True)
    for path in sorted(delta):
        print(f'{delta[path] or "新增目录"}  {part}.img/{path}')
    for path in sorted(before.keys() - after.keys()):
        print(f'删除  {part}.img/{path}')
    if candidate is None:
        return
    tar = scratch / 'partition.tar'
    erofs.write_tar(nodes, tree, tar)
    subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '--workers=6',
                    '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet', candidate, tar], check=True)
    if extract_readback:
        # NoNewPrivs 下 fusermount3 不能挂载。独立解压新镜像，元数据直接读自 EROFS。
        subprocess.run(['fsck.erofs', candidate], check=True)
        readback = scratch / 'readback'
        actual = erofs.fingerprints(erofs.extract(candidate, readback), readback)
        if actual != expected:
            raise ValueError(f'{part} 回读路径、文件摘要或元数据不符')
        count = len(actual)
        print(f'{part} 独立解压回读通过，共 {count} 项')
    else:
        count = r61.mounted_readback(candidate, scratch, expected)
    return {'base_paths': len(before), 'mounted_paths': count, 'changes': delta,
            'removed': sorted(before.keys() - expected.keys()), 'bytes': candidate.stat().st_size,
            'sha256': digest(candidate)}


def build(*, publish=False, work_dir=ROOT, extract_readback=False):
    if publish and (OUT.exists() or OUT.is_symlink()):
        raise FileExistsError(OUT)
    records = base_records()
    images = {part: BASE / (part + '.img') for part in build_dsu.IMAGES}
    for part, image in images.items():
        record = records[part + '_a']
        if image.stat().st_size != record['bytes'] or digest(image) != record['sha256']:
            raise ValueError(f'r59 输入不符 {part}')
    print('r59 五分区大小和摘要一致', flush=True)
    with TemporaryDirectory(dir=work_dir, prefix='.r63-') as tmp:
        root = Path(tmp)
        report = {}
        for part in PLAN:
            image = images[part]
            candidate = root / image.name if publish else None
            with TemporaryDirectory(dir=root) as scratch:
                row = stage(image, Path(scratch), candidate, extract_readback=extract_readback)
            if digest(image) != records[part + '_a']['sha256']:
                raise ValueError(f'基线变化 {part}')
            if publish:
                images[part] = candidate
                report[part] = records[part + '_a'] = row
        if not publish:
            print('离线解包树核验通过，未生成镜像或压缩包')
            return
        trial = root / 'trial'
        build_dsu.build_or_verify(trial, False, images, records, NAME)
        (trial / 'mounted-readback.json').write_text(json.dumps(report, indent=2) + '\n')
        verify(trial)
        if trial.stat().st_dev == OUT.parent.stat().st_dev:
            r61.publish(trial, OUT)
        else:
            shutil.copytree(trial, OUT)
            verify(OUT)
        print(OUT / NAME)


def verify(target=OUT):
    records = base_records()
    report = json.loads((target / 'mounted-readback.json').read_text())
    if not isinstance(report, dict) or report.keys() != PLAN.keys():
        raise ValueError('回读分区集合不符')
    for part, (changes, original, final) in PLAN.items():
        row = report[part]
        removed = sorted(REMOVED) if part == 'system' else []
        if (not isinstance(row, dict) or row.get('changes') != changes or row.get('removed') != removed
                or type(row.get('base_paths')) is not int or row['base_paths'] != original
                or type(row.get('mounted_paths')) is not int or row['mounted_paths'] != final):
            raise ValueError(f'{part} 回读项目不符')
        pin = row.get('sha256')
        if (type(row.get('bytes')) is not int or row['bytes'] <= 0 or not isinstance(pin, str)
                or len(pin) != 64 or any(c not in '0123456789abcdef' for c in pin)):
            raise ValueError(f'{part} 镜像大小或摘要不符')
        records[part + '_a'] = row
    for part, row in report.items():
        files = {k: v for k, v in row['changes'].items() if v is not None}
        r61.check_payload(target / NAME, part, files, row['removed'])
    build_dsu.build_or_verify(target, True, None, records, NAME)
    return records


def lpmake_command(images, output, size=SUPER_SIZE):
    if images.keys() != {*build_dsu.IMAGES, 'vendor_dlkm'}:
        raise ValueError('super 分区集合不符')
    if sum(p.stat().st_size for p in images.values()) >= size - 4 * 1024**2:
        raise ValueError('super 剩余空间不足')
    cmd = ['/usr/bin/lpmake', '--metadata-size', '65536', '--super-name', 'super',
           '--metadata-slots', '3', '--virtual-ab', '--device', f'super:{size}']
    for slot in 'ab':
        group = 'qti_dynamic_partitions_' + slot
        cmd.extend(['--group', f'{group}:{size}'])
        for name, image in images.items():
            part = name + '_' + slot
            length = image.stat().st_size if slot == 'a' else 0
            cmd.extend(['--partition', f'{part}:readonly:{length}:{group}'])
            if slot == 'a':
                cmd.extend(['--image', f'{part}={image}'])
    return [*cmd, '--output', output]


def check_layout(dump, images, size=SUPER_SIZE):
    lines = {line.strip() for line in dump.splitlines()}
    if not {'Metadata slot count: 3', 'Header flags: virtual_ab_device',
            f'Size: {size} bytes'} <= lines:
        raise ValueError('super 元数据不符')
    actual = {}
    for name, sectors in re.findall(r'^super: .*?: (\w+) \((\d+) sectors?\)$', dump, re.M):
        actual[name] = actual.get(name, 0) + int(sectors) * 512
    if actual != {name + '_a': path.stat().st_size for name, path in images.items()}:
        raise ValueError('super 分区名称或扇区数不符')


BINARY = 'META-INF/com/google/android/update-binary'
FIRMWARE = ('abl aop aop_config bluetooth cpucp cust devcfg dsp dtbo featenabler hyp imagefv '
            'keymaster modem qupfw recovery shrm tz uefi uefisecapp vbmeta vbmeta_system '
            'vendor_boot xbl xbl_config xbl_ramdump')


REFERENCE = {
    'bin/zstd': (1390080, 'b2b5618b51c0a9c5913b7d67a6fd2f50edc57293d8eb6a6c270cf994f9601720'),
    'images/abl.img': (204800, 'b1dd83ecc42f2993ab0c72cb03fe21cefb398727320334c93e71ae5f775eb11f'),
    'images/aop.img': (237568, '16edf1814bf65890eeb4e4faa87ff5669a9588797d1511aa528ce56a66c95509'),
    'images/aop_config.img': (16384, 'e092372713dda0d682145c6f9819dacd101d5aae341245c395dfb4498aca9730'),
    'images/bluetooth.img': (2240512, '596da29db736a28d2fc5de61cf8c6cc527a4899c53cee804e6270c89e9de9f2e'),
    'images/boot.img': (201326592, 'a7ef851e92a65ba79e5fadf2f21098a13fd99a97a99ccb58c806e6a02c2b0b98'),
    'images/cpucp.img': (159744, '4750dc83cf4cedecdca5e7b0203ba9d51a06acbe18230cd485010e043caaa3d9'),
    'images/cust.img': (2097152, '3961ac93b17b2cf5f05554cc14ee25753be7e4998d2cadd7cd587d643e7b82dc'),
    'images/devcfg.img': (57344, 'b9b9e319c32f10d565a7d45a907ee4a1838a5e80a3d1fbee2d9c4465c3b2b5db'),
    'images/dsp.img': (67108864, 'e44091efa28d068b5620eac4679e3721f3b269372f28044472aad2bbc0d74cc6'),
    'images/dtbo.img': (24117248, '3e268524b12507ad0a98cb0a9581fef14999d065eb70878ca454577a98e201b0'),
    'images/featenabler.img': (98304, '12458771de7c014f70aab653c1fce11163869d6a384e826f441d03d82f8b6cae'),
    'images/hyp.img': (1257472, 'faccb50134ac9b5d8649241fa1e2f04df2d06aca59f63deae4ad165ee1161139'),
    'images/imagefv.img': (6299648, '5e5a78e3e2455dcea60315aba3e230c6035ff89469d1ed0723374624e60665b2'),
    'images/keymaster.img': (372736, '6065543f55fc871b4321abff0d612c7a45ddf7a9f3d824c0161c61a33a7a8da2'),
    'images/metadata.img': (45132, '139f7ec0d2adddc0b4a63d7bc03014a96196f0b055dcf9f1ef0cc0912ec1b295'),
    'images/modem.img': (274550784, 'd9a4c18ad624ee2da604535b3ae26584e1f5c611e0ed63d0178de52b12b250ba'),
    'images/qupfw.img': (53248, '9cc487ca5f95d1dfc6214885cd13ec4f15ba932968b6e6bb5d05be52551da60b'),
    'images/recovery.img': (104857600, '783b91fafbf72fed55c192d2fb74c18106c6d0dd4807fd54f151535819e310d2'),
    'images/shrm.img': (65536, 'c8c92375f978e86950acfffc81f8048dde93f8ecd7be5b3b2ccdb79510479fe3'),
    'images/tz.img': (3911680, '0fd27e4fc27218ea03c781ee2cdb60b887c2c27891d9bce51a1a96f023e707f9'),
    'images/uefi.img': (2760704, '1b8f83ca53141795c6e92cae2107ca235de6b2d8d9f129a9d7f064b488e554cd'),
    'images/uefisecapp.img': (176128, 'de62757131264204333c13ccde1cc57be943e66c0a683df1b52aa65debbea59e'),
    'images/userdata.img': (3670340, '1bc73470d78a9d0fa0f6d15ea394ea65794166541acde5c902c07b79afeab47a'),
    'images/vbmeta.img': (8192, '081bc67e690a7008423f738d7b789597c4ee033dfe750b3df80d654fc9e80041'),
    'images/vbmeta_system.img': (4096, '3d15ea8f1ed865df2a6a035ac63bb6f3025dc36e7c9f5ca2299dc3577abd143c'),
    'images/vendor_boot.img': (100663296, '29a33368940ebecda0b68e7d92b6336348f2a909cc92ed36e99e8c153ae01c20'),
    'images/xbl.img': (1093632, '196e67c228a319df9154b0f5ad2464fd4c70640461b49de7ca7a85a807d4a7ac'),
    'images/xbl_config.img': (114688, '2b0f55094ef8dba9409dd7a5949434de0d9daf20ab12a692e3aecc57b49cb694'),
    'images/xbl_ramdump.img': (872448, '4af3699352776d85c6175bb006a81f08033befde8ed37be6e5eae21d6711b1f5'),
}


def update_binary():
    script = r'''#!/sbin/sh
set -e
out=/proc/self/fd/$2
zip=$3
blocks=/dev/block/bootdevice/by-name
lang=english
if grep 'PageManager::LoadFileToBuffer loading filename:.*language' /tmp/recovery.log | tail -1 | grep -q zh_; then
    lang=chinese
fi
say() {
    if [ "$lang" = chinese ]; then
        printf 'ui_print %s\nui_print\n' "$1" >>"$out"
    else
        printf 'ui_print %s\nui_print\n' "$2" >>"$out"
    fi
}
choose() {
    while true; do
        key=$(getevent -qlc 1)
        case "$key" in
            *KEY_VOLUMEUP*DOWN*) choice=plus; return ;;
            *KEY_VOLUMEDOWN*DOWN*) choice=minus; return ;;
        esac
    done
}
fail() {
    say "$1，勿重启，请核对后重刷" "$2. Do not reboot. Check and reflash."
    exit 1
}
is_block() {
    [ -b "$1" ]
}
check_block() {
    is_block "$blocks/$1" || fail "无有效块设备 $1" "Invalid block device $1"
    capacity=$(blockdev --getsize64 "$blocks/$1") || fail "无法读取容量 $1" "Cannot size $1"
    [ "$capacity" -ge "$2" ] || fail "分区过小 $1" "Partition too small: $1"
}
flash() {
    targets_for "$1"
    say "刷入 $1" "Flashing $1"
    for target in $targets; do
        unzip -p "$zip" "images/$1.img" >"$blocks/$target" || fail "写入失败 $target" "Write failed: $target"
    done
}
targets_for() {
    if [ "$1" = cust ]; then targets=cust; else targets="${1}_a ${1}_b"; fi
}

say "安装 Marble MagicOS 11 r63" "Installing Marble MagicOS 11 r63"
matched=no
for prop in ro.product.device ro.product.vendor.device ro.product.odm.device ro.build.product; do
    device=$(getprop "$prop") || fail "读取机型失败" "Cannot read device"
    case "$device" in
        marble) matched=yes ;;
        '') ;;
        *) fail "机型不符 $device" "Wrong device: $device" ;;
    esac
done
[ "$matched" = yes ] || fail "无法确认机型" "Unknown device"
command -v sha256sum >/dev/null 2>&1 || fail "缺少 sha256sum" "Missing sha256sum"
command -v bootctl >/dev/null 2>&1 || fail "缺少 bootctl" "Missing bootctl"
cur_slot=$(bootctl get-current-slot) || fail "读取槽位失败" "Cannot read slot"
case "$cur_slot" in
    0|1) ;;
    *) fail "槽位无效" "Invalid slot" ;;
esac
check_block super @SIZE@
for item in @SIZES@; do
    targets_for "${item%:*}"
    for target in $targets; do check_block "$target" "${item#*:}"; done
done
work=$(mktemp -d /tmp/marble.XXXXXX)
data=
trap 'rm -rf "$work"; if [ -n "$data" ]; then rm -rf "$data"; fi' EXIT
unzip -p "$zip" super.sha256 >"$work/super.sha256"
expected=$(cat "$work/super.sha256")
[ "$(wc -c <"$work/super.sha256")" -eq 65 ] && [ "${#expected}" -eq 64 ] &&
    grep -Eq '^[0-9a-f]{64}$' "$work/super.sha256" || fail "super 摘要格式错误" "Invalid super digest"
unzip -p "$zip" bin/zstd >"$work/zstd"
chmod 755 "$work/zstd"
say "运行内存：音量 + 选 8G，音量 - 选 >8G" "RAM: Vol+ 8G, Vol- >8G"
choose
ram=$choice
say "音量 + 保留当前 boot，音量 - 刷入包内 boot 到双槽（首次选 -）" "Vol+ keep current boot, Vol- install bundled boot to both slots (first install: Vol-)"
if [ "$cur_slot" = 1 ]; then
    say "将切到 A 槽，保留会用 boot_b 覆盖 boot_a" "Switching to A. Keeping boot copies boot_b over boot_a."
fi
choose
if [ "$choice" = plus ] && [ "$cur_slot" = 1 ]; then
    boot_size=$(blockdev --getsize64 "$blocks/boot_b")
    check_block boot_a "$boot_size"
    [ "$capacity" -eq "$boot_size" ] || fail "boot 槽大小不同" "Boot slot sizes differ"
fi
say "刷入 super" "Flashing super"
if [ "$ram" = plus ]; then
    data=$(mktemp -d /data/marble.XXXXXX)
    unzip -p "$zip" super.img.zst >"$data/super.img.zst"
    "$work/zstd" -d "$data/super.img.zst" -o "$data/super.img"
    [ "$(wc -c <"$data/super.img")" -eq @SIZE@ ] || fail "super 长度错误" "Wrong super size"
    actual=$(sha256sum "$data/super.img")
    [ "${actual%% *}" = "$expected" ] || fail "super 摘要错误" "Wrong super digest"
    cat "$data/super.img" >"$blocks/super" || fail "super 写入失败" "Super write failed"
else
    (set +e; unzip -p "$zip" super.img.zst; echo "$?" >"$work/unzip.status") |
        (set +e; "$work/zstd" -dc >"$blocks/super"; echo "$?" >"$work/zstd.status")
    [ "$(cat "$work/unzip.status")" = 0 ] && [ "$(cat "$work/zstd.status")" = 0 ] ||
        fail "super 解压或写入失败" "Super extraction or write failed"
fi
sync
actual=$(head -c @SIZE@ "$blocks/super" | sha256sum)
[ "${actual%% *}" = "$expected" ] || fail "super 回读校验失败" "Super readback failed"
for part in @FIRMWARE@; do
    flash "$part"
done
if [ "$choice" = minus ]; then
    flash boot
elif [ "$cur_slot" = 1 ]; then
    cat "$blocks/boot_b" >"$blocks/boot_a" || fail "复制 boot 失败" "Boot copy failed"
    sync
    a=$(sha256sum "$blocks/boot_a")
    b=$(sha256sum "$blocks/boot_b")
    [ "${a%% *}" = "${b%% *}" ] || fail "boot 回读失败" "Boot readback failed"
fi
sync
bootctl set-active-boot-slot 0 || fail "切换到 A 槽失败" "Cannot activate A"
bootctl is-slot-bootable 0 || fail "A 槽不可启动" "Slot A is not bootable"
say "刷机完成" "Installation complete"
'''
    sizes = ' '.join(f"{part}:{REFERENCE[f'images/{part}.img'][0]}" for part in [*FIRMWARE.split(), 'boot'])
    data = (script.replace('@FIRMWARE@', FIRMWARE).replace('@SIZE@', str(SUPER_SIZE))
            .replace('@SIZES@', sizes).encode())
    subprocess.run(['sh', '-n'], input=data, check=True)
    return data


def check_reference(archive):
    names = [name for name in archive.namelist()
             if name == 'bin/zstd' or (name.startswith('images/') and name.endswith('.img'))]
    if sorted(names) != sorted(REFERENCE) or not archive.getinfo(BINARY).file_size:
        raise ValueError('参考包文件清单不符')
    for path, (size, pin) in REFERENCE.items():
        with archive.open(path) as stream:
            actual = file_digest(stream, 'sha256').hexdigest()
        if archive.getinfo(path).file_size != size or actual != pin:
            raise ValueError(f'参考包大小或摘要不符 {path}')
    for name in ('vbmeta', 'vbmeta_system'):
        with archive.open(f'images/{name}.img') as stream:
            header = stream.read(124)
        if header[:4] != b'AVB0' or header[120:124] != (3).to_bytes(4, 'big'):
            raise ValueError(f'{name} AVB flags 不符')


def split_archive(path, threshold=SPLIT_THRESHOLD):
    checksums = {path.name: digest(path)}
    size = path.stat().st_size
    if size <= threshold:
        return checksums
    mib = 1024**2
    boundary = ((size + 2 * mib - 1) // (2 * mib)) * mib
    merged = sha256()
    with path.open('rb') as source:
        for i, remaining in enumerate((boundary, size - boundary), 1):
            volume = path.with_name(f'{path.name}.{i:03}')
            with volume.open('xb') as output:
                while remaining:
                    chunk = source.read(min(8 * mib, remaining))
                    if not chunk:
                        raise ValueError('整包读取不完整')
                    output.write(chunk)
                    remaining -= len(chunk)
            pin = sha256()
            with volume.open('rb') as stream:
                while chunk := stream.read(8 * mib):
                    merged.update(chunk)
                    pin.update(chunk)
            checksums[volume.name] = pin.hexdigest()
    if merged.hexdigest() != checksums[path.name]:
        raise ValueError('分卷合并摘要不符')
    return checksums


def build_flashable(work_dir=ROOT):
    records = verify(OUT)
    if digest(VENDOR_DLKM) != DLKM_SHA:
        raise ValueError('vendor_dlkm 摘要不符')
    target = OUT / FLASHABLE_NAME
    if target.exists():
        raise FileExistsError(target)
    with TemporaryDirectory(dir=work_dir, prefix='.recovery-') as tmp, zipfile.ZipFile(COLOROS_REF) as ref:
        check_reference(ref)
        binary = update_binary()
        root = Path(tmp)
        images = {}
        with zipfile.ZipFile(OUT / NAME) as dsu:
            for part in build_dsu.IMAGES:
                path = root / (part + '.img')
                with dsu.open(path.name) as source, path.open('xb') as output:
                    shutil.copyfileobj(source, output, 8 << 20)
                if digest(path) != records[part + '_a']['sha256']:
                    raise ValueError(f'提取镜像摘要不符 {part}')
                images[part] = path
        images['vendor_dlkm'] = VENDOR_DLKM
        raw = root / 'super.img'
        compressed = root / 'super.img.zst'
        subprocess.run(lpmake_command(images, raw), check=True)
        check_layout(subprocess.check_output(['lpdump', raw], text=True), images)
        if raw.stat().st_size != SUPER_SIZE:
            raise ValueError('super 镜像长度不符')
        super_pin = digest(raw)
        subprocess.run(['zstd', '-T0', '-12', '--force', raw, '-o', compressed], check=True)
        raw.unlink()
        with zipfile.ZipFile(target, 'x', allowZip64=True) as archive:
            for entry in ref.infolist():
                if entry.filename.startswith(('bin/', 'images/')) and not entry.is_dir():
                    info = zipfile.ZipInfo(entry.filename, date_time=entry.date_time)
                    info.compress_type = entry.compress_type
                    info.external_attr = entry.external_attr
                    with ref.open(entry) as source, archive.open(info, 'w') as output:
                        shutil.copyfileobj(source, output, 8 << 20)
            archive.writestr(BINARY, binary)
            archive.writestr('super.sha256', super_pin + '\n')
            archive.write(compressed, compressed.name, compress_type=zipfile.ZIP_STORED)
    checksums = split_archive(target)
    (OUT / 'FLASHABLE_SHA256SUMS.txt').write_text(
        ''.join(f'{pin}  {name}\n' for name, pin in checksums.items()))
    (OUT / 'README_FLASH.txt').write_text(f"""Marble MagicOS 11 r63 卡刷说明

已有完整 {FLASHABLE_NAME} 时跳过合并。只有分卷时，将 .001 和 .002 放在同一目录。
先对照 FLASHABLE_SHA256SUMS.txt 校验分卷，再任选一种方式合并。
Windows 命令提示符
copy /b "{FLASHABLE_NAME}.001"+"{FLASHABLE_NAME}.002" "{FLASHABLE_NAME}"
Linux 或 macOS
cat "{FLASHABLE_NAME}.001" "{FLASHABLE_NAME}.002" > "{FLASHABLE_NAME}"
7-Zip 文件管理器选中 .001 后用「文件 → 合并文件」，或在 MT 管理器选择 .001 使用合并功能自动识别 .002。
合并后用 Windows 的 certutil -hashfile "{FLASHABLE_NAME}" SHA256 或 Linux/macOS 的 shasum -a 256 "{FLASHABLE_NAME}" 核对整包。摘要不符立即停止。

仅适用于 marble。会覆盖 super、单槽 cust、双槽固件及 Recovery，刷前请在电脑上备份数据和原分区。
进入支持 bootctl 和大 ZIP 的 TWRP 或 OrangeFox，点安装，选择完整 ZIP，滑动确认。不要直接刷分卷。
第一次选择运行内存，音量 + 为 8G（需 /data 可写且能容纳压缩文件和 9 GiB 镜像），音量 - 为大于 8G。
第二次选择 boot，音量 + 保留当前 boot，音量 - 写入包内 boot 到双槽，首次安装选音量 -。
最终启用 A 槽。保留时若当前为 B 槽，会用 boot_b 覆盖 boot_a。
确认安装成功后重启系统。如有错误请保留日志，勿强行重启。
""")


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument('--build', action='store_true', help='构建并验证 DSU')
    mode.add_argument('--verify', action='store_true', help='校验已发布的 r63 DSU')
    mode.add_argument('--offline', action='store_true', help='只验证临时解包树（默认）')
    mode.add_argument('--build-flashable', action='store_true', help='从已验证的 DSU 生成 Recovery 包')
    parser.add_argument('--work-dir', type=Path, default=ROOT)
    parser.add_argument('--extract-readback', action='store_true', help='不能挂载 FUSE 时，独立解压并逐项回读镜像')
    args = parser.parse_args()
    work_dir = args.work_dir.resolve()
    work_dir.mkdir(parents=True, exist_ok=True)
    tempfile.tempdir = os.environ['TMPDIR'] = str(work_dir)
    if args.build_flashable:
        build_flashable(work_dir)
    elif args.verify:
        verify()
    else:
        build(publish=args.build, work_dir=work_dir, extract_readback=args.extract_readback)
