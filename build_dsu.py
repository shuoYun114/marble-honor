"""Make a DSU Sideloader ZIP and verify each entry against the audited source image."""
import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import struct
from tempfile import TemporaryDirectory
import zipfile


ROOT = Path(__file__).resolve().parent
READBACK = ROOT / 'work/slim/assembled-bridge/verification.json'
IMAGES = {
    'system': ROOT / 'work/slim/system.img',
    'system_ext': ROOT / 'work/slim/bridge/system_ext.img',
    'product': ROOT / 'work/honor/product.img',
    'vendor': ROOT / 'work/base/vendor.img',
    'odm': ROOT / 'work/base/odm.img',
}
NAME = 'Marble_MagicOS11_11.0.0.117-Slim_DSU-r2.zip'
LOCAL_HEADER = struct.Struct('<4s5H3I2H')
EXTRA_HEADER = struct.Struct('<HH')
ZIP64_PLACEHOLDER = 0xffffffff


def check_local_header(source, entry, offset):
    """Verify the fields consumed by a sequential Android ZIP reader."""
    def fail():
        raise ValueError(f'Invalid DSU local ZIP header: {entry.filename}')

    if entry.header_offset != offset:
        fail()
    source.seek(offset)
    header = source.read(LOCAL_HEADER.size)
    if len(header) != LOCAL_HEADER.size:
        fail()
    (signature, _, flags, method, _, _, crc32, compressed, uncompressed,
     name_length, extra_length) = LOCAL_HEADER.unpack(header)
    if (signature != b'PK\x03\x04' or flags != entry.flag_bits or method != entry.compress_type
            or crc32 != entry.CRC or source.read(name_length) != entry.filename.encode('ascii')):
        fail()
    extra = source.read(extra_length)
    if len(extra) != extra_length:
        fail()
    if ZIP64_PLACEHOLDER in (compressed, uncompressed):
        # Stored images have equal sizes. Both local size fields enter ZIP64 together.
        if compressed != uncompressed:
            fail()
        index = 0
        while index + EXTRA_HEADER.size <= len(extra):
            tag, length = EXTRA_HEADER.unpack_from(extra, index)
            index += EXTRA_HEADER.size
            if index + length > len(extra):
                fail()
            if tag == 1:
                if length < 16:
                    fail()
                uncompressed, compressed = struct.unpack_from('<QQ', extra, index)
                break
            index += length
        else:
            fail()
    if (uncompressed, compressed) != (entry.file_size, entry.compress_size):
        fail()
    return source.tell() + compressed


def check_archive(source, verified):
    records = {}
    offset = 0
    with zipfile.ZipFile(source) as archive:
        if archive.namelist() != [name + '.img' for name in IMAGES]:
            raise ValueError('Unexpected DSU archive entries')
        for name in IMAGES:
            entry = archive.getinfo(name + '.img')
            target = verified[name + '_a']
            if entry.flag_bits & 9 or entry.compress_type != zipfile.ZIP_STORED or entry.file_size != target['bytes']:
                raise ValueError(f'Unexpected DSU entry layout: {entry.filename}')
            offset = check_local_header(source, entry, offset)
            with archive.open(entry) as stream:
                header = stream.read(4096)
                if len(header) < 1037 or header[1024:1028] != bytes.fromhex('e2e1f5e0') or header[1036] != 12:
                    raise ValueError(f'Expected a raw EROFS image with 4 KiB blocks: {entry.filename}')
                hasher = hashlib.sha256(header)
                while chunk := stream.read(8 << 20):
                    hasher.update(chunk)
                digest = hasher.hexdigest()
                if digest != target['sha256']:
                    raise ValueError(f'SHA-256 mismatch: {entry.filename}')
            records[entry.filename] = {'bytes': entry.file_size, 'sha256': digest, 'crc32': f'{entry.CRC:08x}'}
            print(f'Matched {entry.filename} ({entry.file_size:,} bytes)', flush=True)
    source.seek(offset)
    if source.read(4) != b'PK\x01\x02':
        raise ValueError('Expected the ZIP directory immediately after the final DSU image')
    return records


def r17_inputs(verify):
    from inspect_dsu_inputs import R16_REPORT, load_json
    from prepare_dsu_r17_product import (
        APNS_COUNT, APNS_SHA256, APNS_VERSION, DISPLAY_DPI, MODIFIED_PATHS, RELEASE, WORK, read_replacements,
    )
    from prepare_dsu_r17_system import BLKIO_ANCHOR, LEGACY_INIT_COMMANDS, blkio_setup_commands
    from prepare_dsu_r17_system import MODIFIED_PATHS as SYSTEM_PATHS

    r16 = load_json(R16_REPORT)['entries']
    images = {
        'system': WORK / 'system.img',
        'system_ext': ROOT / 'work/dsu/r5/system_ext.img',
        'product': WORK / 'product.img',
        'vendor': ROOT / 'work/dsu/r16/vendor.img',
        'odm': ROOT / 'work/base/odm.img',
    }
    verified = {name + '_a': r16[name + '.img'] for name in ('system_ext', 'vendor', 'odm')}
    for name, modified_paths in (('system', SYSTEM_PATHS), ('product', MODIFIED_PATHS)):
        report = load_json(WORK / f'{name}-verification.json')
        if (report['release'] != RELEASE or report['modified_paths'] != modified_paths
                or report['unrelated_differences']):
            raise ValueError(f'The {RELEASE} {name} image did not pass readback')
        verified[name + '_a'] = report
    expected_commands = [command.decode() for command in LEGACY_INIT_COMMANDS]
    system_report = verified['system_a']
    if (system_report.get('removed_init_commands') != expected_commands
            or system_report.get('blkio_setup_after') != BLKIO_ANCHOR.decode()
            or system_report.get('blkio_setup_commands') != blkio_setup_commands()):
        raise ValueError(f'The {RELEASE} system image verification predates the init cleanup')
    if verified['product_a'].get('display_dpi') != DISPLAY_DPI:
        raise ValueError(f'The {RELEASE} product readback must confirm {DISPLAY_DPI} DPI')
    if verified['product_a'].get('apns') != {
        'sha256': APNS_SHA256, 'version': APNS_VERSION, 'count': APNS_COUNT,
    }:
        raise ValueError(f'The {RELEASE} product readback must confirm the A3.3 APN configuration')
    if not verify:
        expected_apks = {path: hashlib.sha256(content).hexdigest()
                         for path, content in read_replacements().items()}
        if verified['product_a'].get('apk_sha256') != expected_apks:
            raise ValueError(f'The {RELEASE} APKs changed since product readback')
    return images, verified, NAME.replace('-r2.zip', f'-{RELEASE}-refresh-readback.zip')


def r18_inputs(verify):
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import ABOUT_PATH, AGP_PATH, R18, about_apk
    from stage_a33_camera import ADDED_PATHS, ALLOWLIST_PATH, ALLOWLIST_SHA256, ALLOWLIST_SOURCE
    from stage_a33_camera import CAMERA_APK, CAMERA_SHA256, FRAMEWORK_SHA256, FRAMEWORK_SOURCE
    from stage_a33_camera import camera_allowlist, read_pinned_text
    from stage_r18_agp import AGP_SOURCE, patch_agp_config

    images, verified, _ = r17_inputs(verify=True)
    agp = patch_agp_config(AGP_SOURCE.read_bytes())
    allowlist, _, _ = camera_allowlist(read_pinned_text(ALLOWLIST_SOURCE, ALLOWLIST_SHA256),
                                        read_pinned_text(FRAMEWORK_SOURCE, FRAMEWORK_SHA256))
    for partition, changed, added in (
        ('system', [AGP_PATH], []), ('product', [ABOUT_PATH], sorted(ADDED_PATHS)),
    ):
        report = load_json(R18 / f'{partition}-verification.json')
        if (report['release'], report['modified_paths'], report['added_paths']) != ('r18', changed, added):
            raise ValueError(f'The r18 {partition} image did not pass readback')
        hashes = report['payload_sha256']
        if partition == 'system':
            expected = {AGP_PATH: hashlib.sha256(agp).hexdigest()}
        else:
            expected = {CAMERA_APK: CAMERA_SHA256, ALLOWLIST_PATH: hashlib.sha256(allowlist).hexdigest()}
            if not verify:
                expected[ABOUT_PATH] = hashlib.sha256(about_apk()).hexdigest()
        if any(hashes.get(path) != digest for path, digest in expected.items()):
            raise ValueError(f'The r18 {partition} payload differs from the approved inputs')
        images[partition] = R18 / f'{partition}.img'
        verified[partition + '_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r18-camera-agp.zip')


def r19_inputs(verify):
    return scheduling_inputs('r19', verify)


def scheduling_inputs(release, verify):
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import ABOUT_PATH, WORK, about_apk
    from prepare_dsu_r19_scheduling import INIT_PATH

    baseline = r18_inputs if release == 'r19' else r19_inputs
    images, verified, _ = baseline(verify=True)
    directory = WORK / release
    for partition, path in (('system', INIT_PATH), ('product', ABOUT_PATH)):
        report = load_json(directory / f'{partition}-verification.json')
        if (report['release'], report['modified_paths'], report['added_paths']) != (release, [path], []):
            raise ValueError(f'The {release} {partition} image did not pass readback')
        if (partition == 'product' and not verify
                and report['payload_sha256'].get(path) != hashlib.sha256(about_apk(release)).hexdigest()):
            raise ValueError(f'The {release} About overlay changed since product readback')
        images[partition] = directory / f'{partition}.img'
        verified[partition + '_a'] = report
    suffix = 'cpuset' if release == 'r19' else 'cpuctl'
    return images, verified, NAME.replace('-r2.zip', f'-{release}-{suffix}.zip')


def r21_inputs(verify):
    from stage_r21_dolby import DOLBY_SOURCE, patch_audio_effects

    return vendor_release_inputs('r21', 'dolby-music', verify, scheduling_inputs('r20', verify=True),
                                 'etc/audio/sku_ukee/audio_effects.xml',
                                 patch_audio_effects(DOLBY_SOURCE.read_bytes()))


def r22_inputs(verify):
    from stage_r22_cpuset import INIT_PATH, INIT_SOURCE, patch_init

    return vendor_release_inputs('r22', 'cpuset-boot', verify, r21_inputs(verify=True),
                                 INIT_PATH, patch_init(INIT_SOURCE.read_bytes()))


def r23_inputs(verify):
    from stage_r23_iaware import INIT_PATH, INIT_SOURCE, patch_init

    return single_partition_release_inputs(
        'r23', 'iaware-init', verify, r22_inputs(verify=True),
        'system_ext', INIT_PATH, patch_init(INIT_SOURCE.read_bytes()),
    )


def r24_inputs(verify):
    from stage_r24_camera_aux import PROP_PATH, PROP_SOURCE, patch_aux_camera

    return single_partition_release_inputs(
        'r24', 'camera-aux', verify, r23_inputs(verify=True),
        'system_ext', PROP_PATH, patch_aux_camera(PROP_SOURCE.read_bytes()),
    )


def r25_inputs(verify):
    from stage_r25_panel_limit import AGP_PATH, AGP_SOURCE, patch_panel_limit

    return single_partition_release_inputs(
        'r25', 'panel-limit', verify, r24_inputs(verify=True),
        'system', AGP_PATH, patch_panel_limit(AGP_SOURCE.read_bytes()),
    )


def r26_inputs(verify):
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import ABOUT_PATH, WORK
    from stage_r26_pairing import PAIR_PATH, product_payloads

    images, verified, _ = r25_inputs(verify=True)
    directory = WORK / 'r26'
    paths = sorted((ABOUT_PATH, PAIR_PATH))
    report = load_json(directory / 'product-verification.json')
    if (report['release'] != 'r26' or report['modified_paths'] != paths
            or report['added_paths'] or set(report['payload_sha256']) != set(paths)):
        raise ValueError('The r26 product image did not pass readback')
    if not verify:
        expected = {path: hashlib.sha256(content).hexdigest() for path, content in product_payloads().items()}
        if report['payload_sha256'] != expected:
            raise ValueError('The r26 product payloads differ from the approved inputs')
    images['product'] = directory / 'product.img'
    verified['product_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r26-pairing-discovery.zip')


def r27_inputs(verify):
    from stage_r27_camera_memcg import INIT_PATH, INIT_SOURCE, patch_init

    return vendor_release_inputs('r27', 'camera-memcg', verify, r26_inputs(verify=True),
                                 INIT_PATH, patch_init(INIT_SOURCE.read_bytes()))


def r28_inputs(verify):
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import ABOUT_PATH, WORK, about_apk
    from stage_r28_camera_jni import LABELS, payloads

    images, verified, _ = r27_inputs(verify=True)
    directory = WORK / 'r28'
    expected = {path: hashlib.sha256(data).hexdigest() for path, data in payloads().items()}
    for partition, modified, added in (('system_ext', [], sorted(LABELS)), ('product', [ABOUT_PATH], [])):
        report = load_json(directory / f'{partition}-verification.json')
        if (report['release'] != 'r28' or report['modified_paths'] != modified
                or report['added_paths'] != added or set(report['payload_sha256']) != set(modified + added)):
            raise ValueError(f'The r28 {partition} image did not pass readback')
        if partition == 'system_ext' and report['payload_sha256'] != expected:
            raise ValueError('The r28 JNI payloads differ from the approved donor')
        if partition == 'product' and not verify:
            if report['payload_sha256'][ABOUT_PATH] != hashlib.sha256(about_apk('r28')).hexdigest():
                raise ValueError('The r28 About overlay differs from the signed build')
        images[partition] = directory / f'{partition}.img'
        verified[f'{partition}_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r28-camera-jni.zip')


def r29_inputs(verify):
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import ABOUT_PATH, WORK
    from stage_r29_refresh_startup import REFRESH_PATH, product_payloads

    images, verified, _ = r28_inputs(verify=True)
    directory = WORK / 'r29'
    paths = sorted((ABOUT_PATH, REFRESH_PATH))
    report = load_json(directory / 'product-verification.json')
    if (report['release'] != 'r29' or report['modified_paths'] != paths
            or report['added_paths'] or set(report['payload_sha256']) != set(paths)):
        raise ValueError('The r29 product image did not pass readback')
    if not verify:
        expected = {path: hashlib.sha256(data).hexdigest() for path, data in product_payloads().items()}
        if report['payload_sha256'] != expected:
            raise ValueError('The r29 product differs from the signed inputs')
    images['product'] = directory / 'product.img'
    verified['product_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r29-refresh-startup.zip')


def r30_inputs(verify):
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r30_ric import BIN_PATH, RIC_SOURCE, patch_ric

    images, verified, _ = r29_inputs(verify=True)
    directory = WORK / 'r30'
    report = load_json(directory / 'vendor-verification.json')
    if (report['release'] != 'r30' or report['modified_paths'] != [BIN_PATH]
            or report['added_paths'] or report['payload_sha256'] != {
                BIN_PATH: hashlib.sha256(patch_ric(RIC_SOURCE.read_bytes())).hexdigest(),
            }):
        raise ValueError('The r30 vendor image did not pass readback')
    images['vendor'] = directory / 'vendor.img'
    verified['vendor_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r30-ric-ufs.zip')


def r31_inputs(verify):
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r31_cpuset_boost import PATCHED_SHA256

    images, verified, _ = r30_inputs(verify=True)
    directory = WORK / 'r31'
    report = load_json(directory / 'vendor-verification.json')
    baseline = {key: verified['vendor_a'][key] for key in ('bytes', 'sha256')}
    if (report['release'] != 'r31' or report['modified_paths'] != sorted(PATCHED_SHA256)
            or report['added_paths'] or report['payload_sha256'] != PATCHED_SHA256
            or report.get('baseline') != baseline):
        raise ValueError('The r31 vendor image did not pass readback')
    images['vendor'] = directory / 'vendor.img'
    verified['vendor_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r31-cpuset-boost.zip')


def r32_inputs(verify):
    from inspect_dsu_inputs import load_json
    from stage_r32_refresh_replay import ABOUT_PATH, REFRESH_PATH, WORK, product_payloads

    images, verified, _ = r31_inputs(verify=True)
    directory = WORK / 'r32'
    report = load_json(directory / 'product-verification.json')
    paths = sorted((ABOUT_PATH, REFRESH_PATH))
    baseline = {key: verified['product_a'][key] for key in ('bytes', 'sha256')}
    if (report['release'] != 'r32' or report['modified_paths'] != paths
            or report['added_paths'] or set(report['payload_sha256']) != set(paths)
            or report.get('baseline') != baseline):
        raise ValueError('The r32 product image did not pass readback')
    if not verify:
        expected = {path: hashlib.sha256(data).hexdigest() for path, data in product_payloads().items()}
        if report['payload_sha256'] != expected:
            raise ValueError('The r32 product differs from the signed inputs')
    images['product'] = directory / 'product.img'
    verified['product_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r32-refresh-replay.zip')


R31_PUBLISHED_REPORT_SHA256 = 'b57c375e86b2493d86df84b5b5f2576272b6d927df0bc8b01da39b6a746ee675'


R33_PUBLISHED_REPORT_SHA256 = '094ed59457e8b0c5def75f0ed7be8aa4b0f974c81bb85259b4eb133f367f847a'
R34_PUBLISHED_REPORT_SHA256 = '168de5841e743c8ad2136b5ec5fee9cf1a8cfcdbbb10b7453739bc261207cbdc'
R35_PUBLISHED_REPORT_SHA256 = 'd42461f0fcda20fe5c2e8d3847e4a5044a6e6507de7f3c8168dea7d6db8df432'
R36_PUBLISHED_REPORT_SHA256 = '5afe758fb455c32f32a1f333e62d7d6dd597f25bac8e7b852b28996e57906ee1'
R37_PUBLISHED_REPORT_SHA256 = '17ef3e880f754e524c3a8a632992bbd31eb611c02771b3f0bbfa2c287c9adfb0'
R38_PUBLISHED_REPORT_SHA256 = 'e4919583035507cda813d529717cafc7e91b67b8eeeefdd41e26fce27e3d9f31'
R39_PUBLISHED_REPORT_SHA256 = 'bbe413f4a55cd80f3273318efaa820cc093a65bdcdbc772ccafc81f9d0f78d59'
R40_PUBLISHED_REPORT_SHA256 = '80db82fbe10fd402faf5f957582a6f9f321e4f747970210e396767e5009f2c45'
R41_PUBLISHED_REPORT_SHA256 = 'b9962b62adc9288915b027f5062e1d6954aec0bc63003a6e2f078ee60b3f5440'
R42_PUBLISHED_REPORT_SHA256 = '23bd6640956238606366789edce48138984dfd7755ceae7cd156dd401cffddd4'
R43_PUBLISHED_REPORT_SHA256 = '770f38ade41a898e39545d9020ac98c7cc72cd24a5a9d6252bcfe31201f889e6'
R44_PUBLISHED_REPORT_SHA256 = '38947cfc57bfcd5cd3aeb77329d4358a848e40d503b4034f6a865ceeec00bd09'
R45_PUBLISHED_REPORT_SHA256 = '90d98ad7cbf753c05eb0538e82091f62dba98d252a0802612e04d23edeaf7694'
R46_COMPAT_REPORT_SHA256 = 'e2c8a898509e87e3a09192e668d18cceca66f7b9a4ee5d5aa6b43c317868d9a6'
R46_COMPAT_SYSTEM_REPORT_SHA256 = '4665b58037386fd8dc781eac6d971b0999f2f7e7f56a9e1f090edc39d0293f3a'


def verify_published_baseline(inputs, release, expected_digest, *, directory=None):
    images, verified, name = inputs
    report = (directory or ROOT / 'DSU') / f'{Path(name).stem}.verification.json'
    try:
        data = report.read_bytes()
    except FileNotFoundError:
        if directory is not None or release not in ('r45', 'r46-compat', 'r47-window', 'r48-blur', 'r49-sim') or report.is_symlink():
            raise
        from archived_dsu import published_report
        data = published_report(release)
        if json.loads(data)['archive'] != name:
            raise ValueError(f'{release} 归档名称不符')
    if hashlib.sha256(data).hexdigest() != expected_digest:
        raise ValueError(f'The published {release} verification report does not match its pin')
    published = json.loads(data)['entries']
    for partition in IMAGES:
        local_pin = verified[f'{partition}_a']
        published_pin = published[f'{partition}.img']
        if any(local_pin[key] != published_pin[key] for key in ('bytes', 'sha256')):
            raise ValueError(f'The local {release} {partition} pin differs from the published release')
    return images, verified, name


def r33_baseline():
    return verify_published_baseline(r31_inputs(verify=True), 'r31', R31_PUBLISHED_REPORT_SHA256)


def r34_baseline():
    return verify_published_baseline(r33_inputs(verify=True), 'r33', R33_PUBLISHED_REPORT_SHA256)


def r33_inputs(verify):
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r33_agp_default import PROP_PATCHED_SHA256, PROP_PATH

    images, verified, _ = r33_baseline()
    directory = WORK / 'r33'
    report = load_json(directory / 'product-verification.json')
    baseline = {key: verified['product_a'][key] for key in ('bytes', 'sha256')}
    if (report['release'] != 'r33' or report['modified_paths'] != [PROP_PATH]
            or report['added_paths'] or report['payload_sha256'] != {PROP_PATH: PROP_PATCHED_SHA256}
            or report.get('baseline') != baseline):
        raise ValueError('The r33 product image did not pass readback')
    images['product'] = directory / 'product.img'
    verified['product_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r33-agp-boot-default.zip')


def r34_inputs(verify):
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r34_virtual_keyboard import INIT_PATH, INIT_PATCHED_SHA256

    images, verified, _ = r34_baseline()
    directory = WORK / 'r34'
    report = load_json(directory / 'system-verification.json')
    baseline = {key: verified['system_a'][key] for key in ('bytes', 'sha256')}
    if (report['release'] != 'r34' or report['modified_paths'] != [INIT_PATH]
            or report['added_paths'] or report['payload_sha256'] != {INIT_PATH: INIT_PATCHED_SHA256}
            or report.get('baseline') != baseline):
        raise ValueError('The r34 system image did not pass readback')
    images['system'] = directory / 'system.img'
    verified['system_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r34-keyboard-cpuset.zip')


def r35_baseline():
    return verify_published_baseline(r34_inputs(verify=True), 'r34', R34_PUBLISHED_REPORT_SHA256)


def r35_inputs(verify):
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r35_dex2oat import PROFILE_PATH, PROFILE_PATCHED_SHA256

    images, verified, _ = r35_baseline()
    directory = WORK / 'r35'
    report = load_json(directory / 'system-verification.json')
    baseline = {key: verified['system_a'][key] for key in ('bytes', 'sha256')}
    if (report['release'] != 'r35' or report['modified_paths'] != [PROFILE_PATH]
            or report['added_paths'] or report['payload_sha256'] != {PROFILE_PATH: PROFILE_PATCHED_SHA256}
            or report.get('baseline') != baseline):
        raise ValueError('The r35 system image did not pass readback')
    images['system'] = directory / 'system.img'
    verified['system_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r35-dex2oat-cgroup.zip')


def r36_baseline():
    return verify_published_baseline(r35_inputs(verify=True), 'r35', R35_PUBLISHED_REPORT_SHA256)


def r36_inputs():
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r36_agp_game_fps import AGP_PATH, AGP_PATCHED_SHA256

    images, verified, _ = r36_baseline()
    directory = WORK / 'r36'
    report = load_json(directory / 'system-verification.json')
    baseline = {key: verified['system_a'][key] for key in ('bytes', 'sha256')}
    if (report['release'] != 'r36' or report['modified_paths'] != [AGP_PATH]
            or report['added_paths'] or report['payload_sha256'] != {AGP_PATH: AGP_PATCHED_SHA256}
            or report.get('baseline') != baseline):
        raise ValueError('The r36 system image did not pass readback')
    images['system'] = directory / 'system.img'
    verified['system_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r36-agp-game-fps.zip')


def r37_baseline():
    return verify_published_baseline(r36_inputs(), 'r36', R36_PUBLISHED_REPORT_SHA256)


def r37_inputs():
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r37_agp_smooth_switch import AGP_PATH, AGP_PATCHED_SHA256

    images, verified, _ = r37_baseline()
    directory = WORK / 'r37'
    report = load_json(directory / 'system-verification.json')
    baseline = {key: verified['system_a'][key] for key in ('bytes', 'sha256')}
    if (report['release'] != 'r37' or report['modified_paths'] != [AGP_PATH]
            or report['added_paths'] or report['payload_sha256'] != {AGP_PATH: AGP_PATCHED_SHA256}
            or report.get('baseline') != baseline):
        raise ValueError('The r37 system image did not pass readback')
    images['system'] = directory / 'system.img'
    verified['system_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r37-agp-smooth-switch.zip')


def r38_baseline():
    return verify_published_baseline(r37_inputs(), 'r37', R37_PUBLISHED_REPORT_SHA256)


def r38_inputs():
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r38_display_product import ICON_PATH, PAYLOAD_SHA256, TRANSFORMS

    images, verified, _ = r38_baseline()
    directory = WORK / 'r38'
    report = load_json(directory / 'product-verification.json')
    baseline = {key: verified['product_a'][key] for key in ('bytes', 'sha256')}
    if (report['release'] != 'r38' or report['modified_paths'] != sorted(TRANSFORMS)
            or report['added_paths'] != [ICON_PATH] or report['payload_sha256'] != PAYLOAD_SHA256
            or report.get('baseline') != baseline):
        raise ValueError('The r38 product image did not pass readback')
    images['product'] = directory / 'product.img'
    verified['product_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r38-dpi-icon-mask.zip')


def r39_baseline():
    return verify_published_baseline(r38_inputs(), 'r38', R38_PUBLISHED_REPORT_SHA256)


def r39_inputs():
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r39_camera_profiles import PROFILE_PATH, PROFILE_PATCHED_SHA256

    images, verified, _ = r39_baseline()
    directory = WORK / 'r39'
    report = load_json(directory / 'odm-verification.json')
    baseline = {key: verified['odm_a'][key] for key in ('bytes', 'sha256')}
    if (report['release'] != 'r39' or report['modified_paths'] != [PROFILE_PATH]
            or report['added_paths'] or report['payload_sha256'] != {PROFILE_PATH: PROFILE_PATCHED_SHA256}
            or report.get('baseline') != baseline):
        raise ValueError('The r39 ODM image did not pass readback')
    images['odm'] = directory / 'odm.img'
    verified['odm_a'] = report
    return images, verified, NAME.replace('-r2.zip', '-r39-camera-4k.zip')


def r40_baseline():
    return verify_published_baseline(r39_inputs(), 'r39', R39_PUBLISHED_REPORT_SHA256)


def r40_inputs():
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r40_odm_camera import PROFILE_PATCHED_SHA256, PROFILE_PATH
    from stage_r40_system import (
        ADDED_DIRS, ADDED_FILES, EXPECTED_ADDED_SHA256, EXPECTED_MODIFIED_SHA256,
        TRANSFORMS as SYSTEM_TRANSFORMS,
    )
    from stage_r40_vendor_bt import EXPECTED_SHA256 as VENDOR_SHA256, TRANSFORMS as VENDOR_TRANSFORMS

    images, verified, _ = r40_baseline()
    directory = WORK / 'r40'

    sys_report = load_json(directory / 'system-verification.json')
    sys_baseline = {key: verified['system_a'][key] for key in ('bytes', 'sha256')}
    sys_expected = {**EXPECTED_MODIFIED_SHA256, **EXPECTED_ADDED_SHA256}
    if (sys_report['release'] != 'r40'
            or sys_report['modified_paths'] != sorted(SYSTEM_TRANSFORMS)
            or sys_report['added_paths'] != sorted((*ADDED_DIRS, *ADDED_FILES))
            or sys_report['payload_sha256'] != sys_expected
            or sys_report.get('baseline') != sys_baseline):
        raise ValueError('The r40 system image did not pass readback')

    vendor_report = load_json(directory / 'vendor-verification.json')
    vendor_baseline = {key: verified['vendor_a'][key] for key in ('bytes', 'sha256')}
    if (vendor_report['release'] != 'r40'
            or vendor_report['modified_paths'] != sorted(VENDOR_TRANSFORMS)
            or vendor_report['added_paths']
            or vendor_report['payload_sha256'] != VENDOR_SHA256
            or vendor_report.get('baseline') != vendor_baseline):
        raise ValueError('The r40 vendor image did not pass readback')

    odm_report = load_json(directory / 'odm-verification.json')
    odm_baseline = {key: verified['odm_a'][key] for key in ('bytes', 'sha256')}
    if (odm_report['release'] != 'r40'
            or odm_report['modified_paths'] != [PROFILE_PATH]
            or odm_report['added_paths']
            or odm_report['payload_sha256'] != {PROFILE_PATH: PROFILE_PATCHED_SHA256}
            or odm_report.get('baseline') != odm_baseline):
        raise ValueError('The r40 ODM image did not pass readback')

    images['system'] = directory / 'system.img'
    images['vendor'] = directory / 'vendor.img'
    images['odm'] = directory / 'odm.img'
    verified['system_a'] = sys_report
    verified['vendor_a'] = vendor_report
    verified['odm_a'] = odm_report
    return images, verified, NAME.replace('-r2.zip', '-r40-display-bt-sync.zip')


def r41_baseline():
    return verify_published_baseline(r40_inputs(), 'r40', R40_PUBLISHED_REPORT_SHA256)


def r41_inputs():
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r41_product import (
        ABOUT_R41_PATH, EXPECTED_ADDED_SHA256 as PROD_ADDED_SHA256,
        EXPECTED_MODIFIED_SHA256 as PROD_MOD_SHA256, TRANSFORMS as PROD_TRANSFORMS,
    )
    from stage_r41_system import (
        ADDED_FILES as SYS_ADDED_FILES, EXPECTED_ADDED_SHA256 as SYS_ADDED_SHA256,
        EXPECTED_MODIFIED_SHA256 as SYS_MOD_SHA256, TRANSFORMS as SYS_TRANSFORMS,
    )

    images, verified, _ = r41_baseline()
    directory = WORK / 'r41'

    product_report = load_json(directory / 'product-verification.json')
    product_baseline = {key: verified['product_a'][key] for key in ('bytes', 'sha256')}
    expected_prod_payload = {**PROD_MOD_SHA256, **PROD_ADDED_SHA256}
    if (product_report['release'] != 'r41'
            or product_report['modified_paths'] != sorted(PROD_TRANSFORMS)
            or product_report['added_paths'] != [ABOUT_R41_PATH]
            or product_report['payload_sha256'] != expected_prod_payload
            or product_report.get('baseline') != product_baseline):
        raise ValueError('The r41 product image did not pass readback')

    system_report = load_json(directory / 'system-verification.json')
    system_baseline = {key: verified['system_a'][key] for key in ('bytes', 'sha256')}
    expected_sys_payload = {**SYS_MOD_SHA256, **SYS_ADDED_SHA256}
    if (system_report['release'] != 'r41'
            or system_report['modified_paths'] != sorted(SYS_TRANSFORMS)
            or system_report['added_paths'] != sorted(SYS_ADDED_FILES)
            or system_report['payload_sha256'] != expected_sys_payload
            or system_report.get('baseline') != system_baseline):
        raise ValueError('The r41 system image did not pass readback')

    images['product'] = directory / 'product.img'
    images['system'] = directory / 'system.img'
    verified['product_a'] = product_report
    verified['system_a'] = system_report
    return images, verified, NAME.replace('-r2.zip', '-r41-fp-dpi-about.zip')


def r42_baseline():
    return verify_published_baseline(r41_inputs(), 'r41', R41_PUBLISHED_REPORT_SHA256)


def r42_inputs():
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r42_product import EXPECTED_ADDED_SHA256 as PROD_ADDED_SHA256
    from stage_r42_system import (
        EXPECTED_MODIFIED_SHA256 as SYS_MOD_SHA256,
        TRANSFORMS as SYS_TRANSFORMS,
    )

    images, verified, _ = r42_baseline()
    directory = WORK / 'r42'

    product_report = load_json(directory / 'product-verification.json')
    product_baseline = {key: verified['product_a'][key] for key in ('bytes', 'sha256')}
    if (product_report['release'] != 'r42'
            or product_report['modified_paths']
            or product_report['added_paths'] != sorted(PROD_ADDED_SHA256)
            or product_report['payload_sha256'] != PROD_ADDED_SHA256
            or product_report.get('baseline') != product_baseline):
        raise ValueError('The r42 product image did not pass readback')

    system_report = load_json(directory / 'system-verification.json')
    system_baseline = {key: verified['system_a'][key] for key in ('bytes', 'sha256')}
    if (system_report['release'] != 'r42'
            or system_report['modified_paths'] != sorted(SYS_TRANSFORMS)
            or system_report['added_paths']
            or system_report['payload_sha256'] != SYS_MOD_SHA256
            or system_report.get('baseline') != system_baseline):
        raise ValueError('The r42 system image did not pass readback')

    images['product'] = directory / 'product.img'
    images['system'] = directory / 'system.img'
    verified['product_a'] = product_report
    verified['system_a'] = system_report
    return images, verified, NAME.replace('-r2.zip', '-r42-notch-bt-pin-about.zip')


def r43_baseline():
    return verify_published_baseline(r42_inputs(), 'r42', R42_PUBLISHED_REPORT_SHA256)


def r43_inputs():
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r43_odm import (
        EXPECTED_MODIFIED_SHA256 as ODM_MOD_SHA256,
        TRANSFORMS as ODM_TRANSFORMS,
    )
    from stage_r43_product import EXPECTED_ADDED_SHA256 as PROD_ADDED_SHA256
    from stage_r43_system import (
        ADDED_FILES as SYS_ADDED_FILES,
        EXPECTED_ADDED_SHA256 as SYS_ADDED_SHA256,
        EXPECTED_MODIFIED_SHA256 as SYS_MOD_SHA256,
        TRANSFORMS as SYS_TRANSFORMS,
    )

    images, verified, _ = r43_baseline()
    directory = WORK / 'r43'

    product_report = load_json(directory / 'product-verification.json')
    product_baseline = {key: verified['product_a'][key] for key in ('bytes', 'sha256')}
    if (product_report['release'] != 'r43'
            or product_report['modified_paths']
            or product_report['added_paths'] != sorted(PROD_ADDED_SHA256)
            or product_report['payload_sha256'] != PROD_ADDED_SHA256
            or product_report.get('baseline') != product_baseline):
        raise ValueError('The r43 product image did not pass readback')

    system_report = load_json(directory / 'system-verification.json')
    system_baseline = {key: verified['system_a'][key] for key in ('bytes', 'sha256')}
    expected_sys_payload = {**SYS_MOD_SHA256, **SYS_ADDED_SHA256}
    if (system_report['release'] != 'r43'
            or system_report['modified_paths'] != sorted(SYS_TRANSFORMS)
            or system_report['added_paths'] != sorted(SYS_ADDED_FILES)
            or system_report['payload_sha256'] != expected_sys_payload
            or system_report.get('baseline') != system_baseline):
        raise ValueError('The r43 system image did not pass readback')

    odm_report = load_json(directory / 'odm-verification.json')
    odm_baseline = {key: verified['odm_a'][key] for key in ('bytes', 'sha256')}
    if (odm_report['release'] != 'r43'
            or odm_report['modified_paths'] != sorted(ODM_TRANSFORMS)
            or odm_report['added_paths']
            or odm_report['payload_sha256'] != ODM_MOD_SHA256
            or odm_report.get('baseline') != odm_baseline):
        raise ValueError('The r43 ODM image did not pass readback')

    images['product'] = directory / 'product.img'
    images['system'] = directory / 'system.img'
    images['odm'] = directory / 'odm.img'
    verified['product_a'] = product_report
    verified['system_a'] = system_report
    verified['odm_a'] = odm_report
    return images, verified, NAME.replace('-r2.zip', '-r43-nfc-ese-odm-about.zip')


def r44_baseline():
    return verify_published_baseline(r43_inputs(), 'r43', R43_PUBLISHED_REPORT_SHA256)


def r44_inputs():
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r44_product import EXPECTED_ADDED_SHA256 as PROD_ADDED_SHA256
    from stage_r44_system import (
        EXPECTED_MODIFIED_SHA256 as SYS_MOD_SHA256,
        TRANSFORMS as SYS_TRANSFORMS,
        load_ai_manifest,
    )
    from stage_r44_vendor import (
        ADDED_FILES as VENDOR_ADDED_FILES,
        EXPECTED_ADDED_SHA256 as VENDOR_ADDED_SHA256,
        EXPECTED_MODIFIED_SHA256 as VENDOR_MOD_SHA256,
        TRANSFORMS as VENDOR_TRANSFORMS,
    )

    images, verified, _ = r44_baseline()
    directory = WORK / 'r44'

    vendor_report = load_json(directory / 'vendor-verification.json')
    vendor_baseline = {key: verified['vendor_a'][key] for key in ('bytes', 'sha256')}
    expected_vendor_payload = {**VENDOR_MOD_SHA256, **VENDOR_ADDED_SHA256}
    if (vendor_report['release'] != 'r44'
            or vendor_report['modified_paths'] != sorted(VENDOR_TRANSFORMS)
            or vendor_report['added_paths'] != sorted(VENDOR_ADDED_FILES)
            or vendor_report['payload_sha256'] != expected_vendor_payload
            or vendor_report.get('baseline') != vendor_baseline):
        raise ValueError('The r44 vendor image did not pass readback')

    product_report = load_json(directory / 'product-verification.json')
    product_baseline = {key: verified['product_a'][key] for key in ('bytes', 'sha256')}
    if (product_report['release'] != 'r44'
            or product_report['modified_paths']
            or product_report['added_paths'] != sorted(PROD_ADDED_SHA256)
            or product_report['payload_sha256'] != PROD_ADDED_SHA256
            or product_report.get('baseline') != product_baseline):
        raise ValueError('The r44 product image did not pass readback')

    system_report = load_json(directory / 'system-verification.json')
    system_baseline = {key: verified['system_a'][key] for key in ('bytes', 'sha256')}
    ai_manifest = load_ai_manifest()
    expected_sys_added = sorted((*ai_manifest['dirs'], *ai_manifest['files']))
    expected_sys_payload = {
        **SYS_MOD_SHA256,
        **{path: meta['sha256'] for path, meta in ai_manifest['files'].items()},
    }
    if (system_report['release'] != 'r44'
            or system_report['modified_paths'] != sorted(SYS_TRANSFORMS)
            or system_report['added_paths'] != expected_sys_added
            or system_report['payload_sha256'] != expected_sys_payload
            or system_report.get('baseline') != system_baseline):
        raise ValueError('The r44 system image did not pass readback')

    images['vendor'] = directory / 'vendor.img'
    images['product'] = directory / 'product.img'
    images['system'] = directory / 'system.img'
    verified['vendor_a'] = vendor_report
    verified['product_a'] = product_report
    verified['system_a'] = system_report
    return images, verified, NAME.replace('-r2.zip', '-r44-dolby-sensor-ir-ai-about.zip')


def r45_baseline():
    return verify_published_baseline(r44_inputs(), 'r44', R44_PUBLISHED_REPORT_SHA256)


def r45_inputs():
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r45_product import (
        EXPECTED_ADDED_SHA256 as PROD_ADDED_SHA256,
        EXPECTED_MODIFIED_SHA256 as PROD_MOD_SHA256,
    )
    from stage_r45_system import (
        EXPECTED_MODIFIED_SHA256 as SYS_MOD_SHA256,
        TRANSFORMS as SYS_TRANSFORMS,
        relocated_ai_manifest,
    )
    from stage_r45_vendor import (
        EXPECTED_MODIFIED_SHA256 as VENDOR_MOD_SHA256,
        TRANSFORMS as VENDOR_TRANSFORMS,
    )

    images, verified, _ = r45_baseline()
    directory = WORK / 'r45'

    vendor_report = load_json(directory / 'vendor-verification.json')
    vendor_baseline = {key: verified['vendor_a'][key] for key in ('bytes', 'sha256')}
    if (vendor_report['release'] != 'r45'
            or vendor_report['modified_paths'] != sorted(VENDOR_TRANSFORMS)
            or vendor_report['added_paths']
            or vendor_report.get('removed_paths')
            or vendor_report['payload_sha256'] != VENDOR_MOD_SHA256
            or vendor_report.get('baseline') != vendor_baseline):
        raise ValueError('The r45 vendor image did not pass readback')

    product_report = load_json(directory / 'product-verification.json')
    product_baseline = {key: verified['product_a'][key] for key in ('bytes', 'sha256')}
    expected_product_payload = {**PROD_MOD_SHA256, **PROD_ADDED_SHA256}
    if (product_report['release'] != 'r45'
            or product_report['modified_paths'] != sorted(PROD_MOD_SHA256)
            or product_report['added_paths'] != sorted(PROD_ADDED_SHA256)
            or product_report.get('removed_paths')
            or product_report['payload_sha256'] != expected_product_payload
            or product_report.get('baseline') != product_baseline):
        raise ValueError('The r45 product image did not pass readback')

    system_report = load_json(directory / 'system-verification.json')
    system_baseline = {key: verified['system_a'][key] for key in ('bytes', 'sha256')}
    reloc = relocated_ai_manifest()
    expected_sys_added = sorted((*reloc['added_dirs'], *reloc['added_files']))
    expected_sys_removed = sorted((*reloc['removed_dirs'], *reloc['removed_files']))
    expected_sys_payload = {
        **SYS_MOD_SHA256,
        **{path: meta['sha256'] for path, meta in reloc['added_files'].items()},
    }
    if (system_report['release'] != 'r45'
            or system_report['modified_paths'] != sorted(SYS_TRANSFORMS)
            or system_report['added_paths'] != expected_sys_added
            or system_report.get('removed_paths') != expected_sys_removed
            or system_report['payload_sha256'] != expected_sys_payload
            or system_report.get('baseline') != system_baseline):
        raise ValueError('The r45 system image did not pass readback')

    images['vendor'] = directory / 'vendor.img'
    images['product'] = directory / 'product.img'
    images['system'] = directory / 'system.img'
    verified['vendor_a'] = vendor_report
    verified['product_a'] = product_report
    verified['system_a'] = system_report
    return images, verified, NAME.replace('-r2.zip', '-r45-lirc-nfc-dpi-glass-ai-about.zip')


def r46_baseline():
    # r45 之前的发布包及报告不再齐备时，从已固定的五份原始分区回读开始。
    # 原发布报告仍须逐字节匹配同一个 SHA-256，已有文件不允许回退。
    report = ROOT / 'DSU' / NAME.replace('-r2.zip', '-r45-lirc-nfc-dpi-glass-ai-about.verification.json')
    if not report.exists() and not report.is_symlink():
        import archived_dsu
        inputs = archived_dsu.r45_inputs()
    else:
        inputs = r45_inputs()
    return verify_published_baseline(inputs, 'r45', R45_PUBLISHED_REPORT_SHA256)


def r46_inputs(release='r46'):
    """仅 system 改动的试验包，沿用 r45 的产品覆盖包和其余分区。"""
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import WORK
    from stage_r46_system import system_plan

    _, pins = system_plan(release)
    images, verified, _ = r46_baseline()
    directory = WORK / (release if release == 'r46' else f'{release}-trial')
    report = load_json(directory / 'system-verification.json')
    baseline = {key: verified['system_a'][key] for key in ('bytes', 'sha256')}
    if (report['release'] != release or report['baseline'] != baseline
            or report['modified_paths'] != sorted(pins)
            or report['added_paths'] or report.get('removed_paths')
            or report['payload_sha256'] != pins):
        raise ValueError(f'{release} system 未通过基线或回读检查')
    images['system'] = directory / 'system.img'
    verified['system_a'] = report
    return images, verified, NAME.replace('-r2.zip', f'-{release}-power-nfc-brightness-trial.zip')


def r47_baseline():
    """只接受交付的 r46-compat 测试包和其实际挂载回读结果。"""
    from prepare_dsu_r18 import WORK

    data = (WORK / 'r46-compat-trial/system-verification.json').read_bytes()
    if hashlib.sha256(data).hexdigest() != R46_COMPAT_SYSTEM_REPORT_SHA256:
        raise ValueError('r46-compat system 回读报告 SHA-256 不匹配')
    inputs = r46_inputs('r46-compat')
    if inputs[1]['system_a'] != json.loads(data) or inputs[1]['system_a'].get('mounted_readback') is not True:
        raise ValueError('r46-compat system 挂载回读结果不符')
    return verify_published_baseline(inputs, 'r46-compat', R46_COMPAT_REPORT_SHA256)


def r47_inputs():
    from preflight_r47 import RELEASE, expected_report
    from prepare_dsu_r18 import WORK

    images, verified, _ = r47_baseline()
    directory = WORK / (RELEASE + '-trial')
    report = json.loads((directory / 'system-verification.json').read_bytes())
    if (report.get('mounted_readback') is not True
            or report != expected_report(verified['system_a'], True)):
        raise ValueError('r47-window system 正式挂载回读与目标不符')
    images['system'] = directory / 'system.img'
    verified['system_a'] = report
    name = NAME.replace('-r2.zip', '-r47-window-sim-touch-power-trial.zip')
    return images, verified, name


def r48_inputs():
    from preflight_r48 import RELEASE, WORK, baseline, expected_report

    return _system_trial(RELEASE, WORK, baseline, expected_report, 'blur-sim-touch-power', 'r48')


def r49_inputs():
    from preflight_r49 import SIM_RELEASE, WORK, baseline, expected_report

    return _system_trial(SIM_RELEASE, WORK, baseline, expected_report, 'sim-touch-boot', 'r49')


def r50_inputs():
    from preflight_r50 import RELEASE, WORK, baseline, expected_report

    return _system_trial(RELEASE, WORK, baseline, expected_report, 'tree-sim-touch', 'r50')


def r51_inputs():
    from preflight_r51 import RELEASE, WORK, baseline, expected_report

    return _system_trial(RELEASE, WORK, baseline, expected_report, 'card-sim-touch', 'r51')


def r52_inputs():
    from preflight_r52 import RELEASE, WORK, baseline, expected_report

    return _system_trial(RELEASE, WORK, baseline, expected_report, 'daily-touch-power', 'r52')


def r53_inputs():
    from preflight_r53 import RELEASE, WORK, baseline, expected_report

    return _system_trial(RELEASE, WORK, baseline, expected_report, 'stability-freezer-display', 'r53')


def r54_inputs():
    from preflight_r54 import RELEASE, WORK, baseline, expected_report

    return _system_trial(RELEASE, WORK, baseline, expected_report, 'display-brightness-touch', 'r54')


def r55_inputs():
    from preflight_r55 import RELEASE, WORK, baseline, expected_report

    return _system_trial(RELEASE, WORK, baseline, expected_report, 'recovery-sim-radio-sync', 'r55')


def r56_inputs():
    from preflight_r56 import RELEASE, WORK, baseline, expected_report

    return _system_trial(RELEASE, WORK, baseline, expected_report, 'touch-boot-refresh-charge', 'r56')


def r57_inputs():
    from preflight_r57 import RELEASE, WORK, baseline, expected_report

    return _system_trial(RELEASE, WORK, baseline, expected_report, 'carrier-sim-ims', 'r57')


R58_PUBLISHED_REPORT_SHA256 = '9bfee67ad6ddd71cec33d353d94b29cb3b1243075e54f4e6e55432640c0a89a8'


def verify_retained_r58(directory):
    """旧版输入已清理时，仅复验固定的 r58 发布包。不提供构建或发布输入。"""
    name = NAME.replace('-r2.zip', '-r58-background-freezer-metadata-trial.zip')
    output = directory / name
    sidecar = output.with_suffix('.verification.json')
    data = sidecar.read_bytes()
    if hashlib.sha256(data).hexdigest() != R58_PUBLISHED_REPORT_SHA256:
        raise ValueError(f'r58 发布报告摘要不符：{sidecar}')
    published = json.loads(data)
    pins = {part + '_a': published['entries'][part + '.img'] for part in IMAGES}
    report = archive_report(output, pins, name)
    if report != published:
        raise ValueError(f'r58 整包与发布报告不符：{output}')
    print(f'{output} ({report["archive_bytes"]:,} bytes)\nSHA-256 {report["sha256"]}')


def r58_inputs():
    from preflight_r58 import RELEASE, WORK, baseline, expected_report

    return _system_trial(RELEASE, WORK, baseline, expected_report, 'background-freezer-metadata', 'r58')


def _system_trial(release, work, baseline, expected_report, suffix, version):
    images, verified, _ = baseline()
    directory = work / (release + '-trial')
    report = json.loads((directory / 'system-verification.json').read_bytes())
    if report != expected_report(verified['system_a'], True) or report.get('mounted_readback') is not True:
        raise ValueError(f'{release} 实际挂载报告与候选不符')
    images['system'] = directory / 'system.img'
    verified['system_a'] = report
    return images, verified, NAME.replace('-r2.zip', f'-{version}-{suffix}-trial.zip')


def vendor_release_inputs(release, suffix, verify, baseline, vendor_path, payload):
    return single_partition_release_inputs(release, suffix, verify, baseline, 'vendor', vendor_path, payload)


def single_partition_release_inputs(release, suffix, verify, baseline, target, target_path, payload):
    from inspect_dsu_inputs import load_json
    from prepare_dsu_r18 import ABOUT_PATH, WORK, about_apk

    images, verified, _ = baseline
    directory = WORK / release
    expected = {target: hashlib.sha256(payload).hexdigest()}
    if not verify:
        expected['product'] = hashlib.sha256(about_apk(release)).hexdigest()
    for partition, path in ((target, target_path), ('product', ABOUT_PATH)):
        report = load_json(directory / f'{partition}-verification.json')
        if (report['release'] != release or report['modified_paths'] != [path]
                or report.get('added_paths') or set(report['payload_sha256']) != {path}):
            raise ValueError(f'The {release} {partition} image did not pass readback')
        if partition in expected and report['payload_sha256'][path] != expected[partition]:
            raise ValueError(f'The {release} {partition} payload differs from the approved input')
        images[partition] = directory / f'{partition}.img'
        verified[partition + '_a'] = report
    return images, verified, NAME.replace('-r2.zip', f'-{release}-{suffix}.zip')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output-dir', type=Path)
    parser.add_argument('--verify', action='store_true', help='Verify an existing archive without updating its report')
    parser.add_argument('--zygote64', action='store_true', help='Use the r3 vendor image with only 64-bit Zygote')
    parser.add_argument('--preload-fix', action='store_true', help='Use the r4 system and 64-bit Zygote vendor')
    parser.add_argument('--native-arm32', action='store_true', help='Use r4 plus the r5 native ARM32 execution configuration')
    parser.add_argument('--framework-arm64', action='store_true', help='Use the r6 64-bit framework ABI configuration')
    parser.add_argument('--panel-config', action='store_true', help='Use r7 with marble panel profiles and bundled WebView')
    parser.add_argument('--device-info', action='store_true', help='Use r8 with corrected device identity and a display overlay')
    parser.add_argument('--bluetooth-compat', action='store_true', help='Use r9 with the Bluetooth pairing compatibility configuration')
    parser.add_argument('--refresh-rate', action='store_true', help='Use r10 with the marble refresh-rate compatibility component')
    parser.add_argument('--scheduler-compat', action='store_true', help='Use r11 with migrated Honor CPU task profiles')
    parser.add_argument('--about-version', action='store_true', help='Use r12 with a port version row in About Phone')
    parser.add_argument('--about-pairing', action='store_true', help='Use r13 with the corrected About overlay and Bluetooth pairing app')
    parser.add_argument('--carrier-defaults', action='store_true', help='Use r14 with the first-setup network default migration')
    parser.add_argument('--marble-cutout', action='store_true', help='Use r15 with the marble status bar geometry')
    parser.add_argument('--vendor-cgroups', action='store_true', help='Use r16 with updated vendor media service placement')
    parser.add_argument('--refresh-readback', action='store_true',
                        help='Use r17 with refresh-rate write readback and cgroup v2 init cleanup')
    parser.add_argument('--camera-agp', action='store_true',
                        help='Use r18 with the A3.3 camera and 90 Hz AGP setting')
    parser.add_argument('--honor-cpuset', action='store_true',
                        help='Use r19 with the missing Honor cpuset groups')
    parser.add_argument('--honor-cpuctl', action='store_true',
                        help='Use r20 with the missing Honor CPU controller groups')
    parser.add_argument('--dolby-music', action='store_true', help='Use the r21 Dolby music configuration')
    parser.add_argument('--cpuset-boot', action='store_true', help='Use the r22 boot-time cpuset snapshot')
    parser.add_argument('--iaware-init', action='store_true', help='Use the r23 iAware init cleanup')
    parser.add_argument('--camera-aux', action='store_true', help='Use the r24 auxiliary camera integration')
    parser.add_argument('--panel-limit', action='store_true', help='Use the r25 marble AGP panel limits')
    parser.add_argument('--pairing-discovery', action='store_true', help='Use the r26 Bluetooth pairing helper')
    parser.add_argument('--camera-memcg', action='store_true', help='Use the r27 camera memory cgroup cleanup')
    parser.add_argument('--camera-jni', action='store_true', help='Use the r28 A3.3 camera JNI dependencies')
    parser.add_argument('--refresh-startup', action='store_true', help='Use the r29 refresh helper startup retry')
    parser.add_argument('--ric-ufs', action='store_true', help='Use r30 with the MI_RIC UFS sampling fix')
    parser.add_argument('--cpuset-boost', action='store_true', help='Use r31 with the foreground/boost cpuset fix')
    parser.add_argument('--refresh-replay', action='store_true', help='Use r32 with the Honor refresh setting replay')
    parser.add_argument('--agp-boot-default', action='store_true', help='Use r33 with the Honor adaptive refresh boot default')
    parser.add_argument('--keyboard-cpuset', action='store_true', help='Use r34 with the virtual keyboard service cpuset fix')
    parser.add_argument('--dex2oat-cgroup', action='store_true', help='Use r35 with the ART compilation task-profile fix')
    parser.add_argument('--agp-game-fps', action='store_true', help='Use r36 with the sgame AGP refresh compatibility fix')
    parser.add_argument('--agp-smooth-switch', action='store_true', help='Use r37 with the AGP smooth display switch at parser scope')
    parser.add_argument('--dpi-icon-mask', action='store_true', help='Use r38 with 380 DPI and a rounded adaptive icon mask')
    parser.add_argument('--camera-4k', action='store_true', help='Use r39 with the main rear-camera 2160p profile')
    parser.add_argument('--display-bt-sync', action='store_true', help='Use r40 with 120Hz sync, 380 real DPI, default icon masks, A2DP AOSP audio and H.264 60fps cap')
    parser.add_argument('--fp-dpi-about', action='store_true', help='Use r41 with 375 DPI, r41 About Phone RRO, side fingerprint fix and default theme description')
    parser.add_argument('--notch-bt-pin-about', action='store_true', help='Use r42 with notch/capsule alignment, lockscreen PIN style fix, LHDC soft-codec disable and r42 About Phone RRO')
    parser.add_argument('--nfc-ese-odm-about', action='store_true', help='Use r43 with com.hihonor.nfc shared library fix, legacy OPLUS ODM cleanup and r43 About Phone RRO')
    parser.add_argument('--dolby-sensor-ir-ai-about', action='store_true', help='Use r44 with Dolby Atmos enable, 8 marble sensor features, top IR/optical psensor fix, generic Voice/Vision AI engines and r44 About Phone RRO')
    parser.add_argument('--lirc-nfc-dpi-glass-ai-about', action='store_true',
                        help='Use r45 with IR, NFC, 459 DPI, dual light sensors, relocated AI engines and r45 About Phone RRO')
    parser.add_argument('--power-nfc-brightness', action='store_true',
                        help='r46 系统分区试验包：后台冻结、功耗、NFC 和自动亮度')
    parser.add_argument('--r46-variant', choices=('r46', 'r46-avatar', 'r46-compat'),
                        help='指定 r46 已挂载回读的试验版本')
    parser.add_argument('--r47-window', action='store_true', help='r47 标准读卡、双击亮屏和头像任务试验包')
    parser.add_argument('--r48-blur', action='store_true', help='r48 视图模糊启动默认值试验包')
    parser.add_argument('--r49-sim', action='store_true', help='r49 读卡容错与双击启动恢复试验包')
    parser.add_argument('--r50-tree', action='store_true', help='r50 同步系统服务校验树试验包')
    parser.add_argument('--r51-card', action='store_true', help='r51 SIM 资料选择试验包')
    parser.add_argument('--r52-daily', action='store_true', help='双击、后台任务、刷新率与快充显示合并试验包')
    parser.add_argument('--r53-stability', action='store_true', help='后台冻结、息屏轮询、刷新率和快充显示合并试验包')
    parser.add_argument('--r54-display', action='store_true', help='自动亮度、手势、刷新率和充电图标合并试验包')
    parser.add_argument('--r55-recovery', action='store_true', help='双卡、无线电重绑与显示服务恢复合并试验包')
    parser.add_argument('--r56-touch', action='store_true', help='双击亮屏开机与重试、刷新率和插拔线恢复合并试验包')
    parser.add_argument('--r57-carrier', action='store_true', help='读卡异常、运营商策略重载和 IMS 服务订阅映射合并试验包')
    parser.add_argument('--r58-background', action='store_true', help='后台冻结重排、失败恢复和电话框架标记修复合并试验包')
    args = parser.parse_args()
    if args.output_dir is None:
        args.output_dir = ROOT / ('linux-dsu/DSU' if args.r56_touch or args.r57_carrier or args.r58_background else 'DSU')
    for variant, inputs in (('r47_window', r47_inputs), ('r48_blur', r48_inputs),
                            ('r49_sim', r49_inputs), ('r50_tree', r50_inputs), ('r51_card', r51_inputs),
                            ('r52_daily', r52_inputs), ('r53_stability', r53_inputs), ('r54_display', r54_inputs),
                            ('r55_recovery', r55_inputs), ('r56_touch', r56_inputs), ('r57_carrier', r57_inputs),
                            ('r58_background', r58_inputs)):
        if not getattr(args, variant):
            continue
        if any(value for key, value in vars(args).items()
               if key not in (variant, 'verify', 'output_dir')):
            parser.error('试验包不可与其他候选组合')
        try:
            images, verified, name = inputs()
        except FileNotFoundError as error:
            # 仅允许缺失历史输入。当前版本的回读或归档错误必须原样报告。
            if not (args.verify and variant == 'r58_background' and error.filename):
                raise
            missing = Path(error.filename)
            history = (ROOT / 'work', ROOT / 'DSU', ROOT / 'linux-dsu/r56-touch-trial',
                       ROOT / 'linux-dsu/r57-carrier-trial', ROOT / 'linux-dsu/DSU')
            if not any(missing.is_relative_to(path) for path in history) or missing.is_symlink():
                raise
            return verify_retained_r58(args.output_dir)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.r46_variant and not args.power_nfc_brightness:
        parser.error('--r46-variant 需要 --power-nfc-brightness')
    if args.power_nfc_brightness:
        images, verified, name = r46_inputs(args.r46_variant or 'r46')
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.lirc_nfc_dpi_glass_ai_about:
        images, verified, name = r45_inputs()
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.dolby_sensor_ir_ai_about:
        images, verified, name = r44_inputs()
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.nfc_ese_odm_about:
        images, verified, name = r43_inputs()
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.notch_bt_pin_about:
        images, verified, name = r42_inputs()
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.fp_dpi_about:
        images, verified, name = r41_inputs()
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.display_bt_sync:
        images, verified, name = r40_inputs()
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.camera_4k:
        images, verified, name = r39_inputs()
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.dpi_icon_mask:
        images, verified, name = r38_inputs()
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.agp_smooth_switch:
        images, verified, name = r37_inputs()
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.agp_game_fps:
        images, verified, name = r36_inputs()
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.dex2oat_cgroup:
        images, verified, name = r35_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.keyboard_cpuset:
        images, verified, name = r34_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.agp_boot_default:
        images, verified, name = r33_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.refresh_replay:
        images, verified, name = r32_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.cpuset_boost:
        images, verified, name = r31_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.ric_ufs:
        images, verified, name = r30_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.refresh_startup:
        images, verified, name = r29_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.camera_jni:
        images, verified, name = r28_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.camera_memcg:
        images, verified, name = r27_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.pairing_discovery:
        images, verified, name = r26_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.panel_limit:
        images, verified, name = r25_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.camera_aux:
        images, verified, name = r24_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.iaware_init:
        images, verified, name = r23_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.cpuset_boot:
        images, verified, name = r22_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.dolby_music:
        images, verified, name = r21_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.honor_cpuctl:
        images, verified, name = scheduling_inputs('r20', args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.honor_cpuset:
        images, verified, name = r19_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.camera_agp:
        images, verified, name = r18_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.refresh_readback:
        images, verified, name = r17_inputs(args.verify)
        build_or_verify(args.output_dir, args.verify, images, verified, name)
        return
    if args.vendor_cgroups:
        args.marble_cutout = True
    if args.marble_cutout:
        args.carrier_defaults = True
    if args.carrier_defaults:
        args.about_pairing = True
    if args.about_pairing:
        args.about_version = True
    if args.about_version:
        args.scheduler_compat = True
    if args.scheduler_compat:
        args.refresh_rate = True
    if args.refresh_rate:
        args.bluetooth_compat = True
    if args.bluetooth_compat:
        args.device_info = True
    if args.device_info:
        args.panel_config = True
    if args.panel_config:
        args.framework_arm64 = True
    if args.framework_arm64:
        args.native_arm32 = True
    if args.native_arm32:
        args.preload_fix = True
    images = IMAGES.copy()
    verified = json.loads(READBACK.read_text())['partitions']
    name = NAME
    if args.zygote64 or args.preload_fix:
        report_path = ROOT / 'work/dsu/r3/vendor-verification.json'
        report = json.loads(report_path.read_text())
        if report['filesystem_differences'] != ['build.prop']:
            raise ValueError('The r3 vendor image did not pass the readback check')
        images['vendor'] = report_path.with_name('vendor.img')
        verified['vendor_a'] = report
        name = NAME.replace('-r2.zip', '-r3-zygote64.zip')
    if args.preload_fix:
        report_path = ROOT / 'work/dsu/r4/system-verification.json'
        report = json.loads(report_path.read_text())
        if report['modified_path'] != 'system/framework/services-magic.jar' or report['unrelated_differences']:
            raise ValueError('The r4 system image did not pass the readback check')
        images['system'] = report_path.with_name('system.img')
        verified['system_a'] = report
        name = NAME.replace('-r2.zip', '-r4-preload-fix.zip')
    if args.native_arm32:
        report_path = ROOT / 'work/dsu/r5/system-ext-verification.json'
        report = json.loads(report_path.read_text())
        if report['filesystem_differences'] != ['etc/init/tango-binfmt.rc']:
            raise ValueError('The r5 system_ext image did not pass readback')
        images['system_ext'] = report_path.with_name('system_ext.img')
        verified['system_ext_a'] = report
        name = NAME.replace('-r2.zip', '-r5-native-arm32.zip')
    if args.framework_arm64:
        report_path = ROOT / 'work/dsu/r6/product-verification.json'
        report = json.loads(report_path.read_text())
        if report['filesystem_differences'] != ['etc/build.prop']:
            raise ValueError('The r6 product image did not pass readback')
        images['product'] = report_path.with_name('product.img')
        verified['product_a'] = report
        name = NAME.replace('-r2.zip', '-r6-framework-arm64.zip')
    if args.panel_config:
        from prepare_dsu_r7_product import APK_PATH, PANEL_PATHS, USER_CONFIG_PATH
        report_path = ROOT / 'work/dsu/r7/product-verification.json'
        report = json.loads(report_path.read_text())
        expected = sorted({APK_PATH, *PANEL_PATHS, USER_CONFIG_PATH, 'app/WebViewGoogle', 'etc/displayconfig'})
        if report['added_paths'] != expected or report['unrelated_differences']:
            raise ValueError('The r7 product image did not pass readback')
        images['product'] = report_path.with_name('product.img')
        verified['product_a'] = report
        name = NAME.replace('-r2.zip', '-r7-panel-webview.zip')
    if args.device_info:
        from prepare_dsu_r7_product import BUILD_PROP, OVERLAY_PATH
        report_path = ROOT / 'work/dsu/r8/product-verification.json'
        report = json.loads(report_path.read_text())
        if report['added_paths'] != ['overlay', OVERLAY_PATH] or report['modified_paths'] != [BUILD_PROP]:
            raise ValueError('The r8 product image did not pass readback')
        images['product'] = report_path.with_name('product.img')
        verified['product_a'] = report
        name = NAME.replace('-r2.zip', '-r8-marble-display.zip')
    if args.bluetooth_compat:
        from prepare_dsu_r9_product import CONFIG_PATH
        report_path = ROOT / 'work/dsu/r9/product-verification.json'
        report = json.loads(report_path.read_text())
        if report['added_paths'] != [CONFIG_PATH] or report['unrelated_differences']:
            raise ValueError('The r9 product image did not pass readback')
        images['product'] = report_path.with_name('product.img')
        verified['product_a'] = report
        name = NAME.replace('-r2.zip', '-r9-bluetooth-compat.zip')
    if args.refresh_rate:
        from prepare_dsu_r10_product import ADDED_PATHS
        report_path = ROOT / 'work/dsu/r10/product-verification.json'
        report = json.loads(report_path.read_text())
        if report['added_paths'] != ADDED_PATHS or report['unrelated_differences']:
            raise ValueError('The r10 product image did not pass readback')
        images['product'] = report_path.with_name('product.img')
        verified['product_a'] = report
        name = NAME.replace('-r2.zip', '-r10-refresh-rate.zip')
    if args.scheduler_compat:
        from prepare_dsu_r11_system import FILES, PROFILE_PATH
        report_path = ROOT / 'work/dsu/r11/system-verification.json'
        report = json.loads(report_path.read_text())
        if report['modified_paths'] != sorted(FILES | {PROFILE_PATH}) or report['unrelated_differences']:
            raise ValueError('The r11 system image did not pass readback')
        images['system'] = report_path.with_name('system.img')
        verified['system_a'] = report
        name = NAME.replace('-r2.zip', '-r11-scheduling.zip')
    if args.about_version:
        from prepare_dsu_r12_product import APK_PATH, RELEASE, WORK
        report_path = WORK / 'product-verification.json'
        report = json.loads(report_path.read_text())
        if report['added_paths'] != [APK_PATH] or report['unrelated_differences'] or report['release'] != RELEASE:
            raise ValueError(f'The {RELEASE} product image did not pass readback')
        images['product'] = report_path.with_name('product.img')
        verified['product_a'] = report
        name = NAME.replace('-r2.zip', f'-{RELEASE}-about-version.zip')
    if args.about_pairing:
        from prepare_dsu_r13_product import ADDED_PATHS, MODIFIED_PATHS, RELEASE, WORK
        report_path = WORK / 'product-verification.json'
        report = json.loads(report_path.read_text())
        if (report['added_paths'] != ADDED_PATHS or report['modified_paths'] != MODIFIED_PATHS
                or report['unrelated_differences'] or report['release'] != RELEASE):
            raise ValueError(f'The {RELEASE} product image did not pass readback')
        images['product'] = report_path.with_name('product.img')
        verified['product_a'] = report
        name = NAME.replace('-r2.zip', f'-{RELEASE}-about-pairing.zip')
    if args.carrier_defaults:
        from prepare_dsu_r14_product import ADDED_PATHS, MODIFIED_PATHS, RELEASE, WORK
        report_path = WORK / 'product-verification.json'
        report = json.loads(report_path.read_text())
        if (report['added_paths'] != ADDED_PATHS or report['modified_paths'] != MODIFIED_PATHS
                or report['unrelated_differences'] or report['release'] != RELEASE):
            raise ValueError(f'The {RELEASE} product image did not pass readback')
        images['product'] = report_path.with_name('product.img')
        verified['product_a'] = report
        name = NAME.replace('-r2.zip', f'-{RELEASE}-carrier-defaults.zip')
    if args.marble_cutout:
        from prepare_dsu_r15_system import OVERLAY_PATH, WORK
        from prepare_dsu_r15_product import APK_PATH, RELEASE
        system_report = json.loads((WORK / 'system-verification.json').read_text())
        product_report = json.loads((WORK / 'product-verification.json').read_text())
        if (system_report['modified_paths'] != [OVERLAY_PATH] or system_report['unrelated_differences']
                or product_report['modified_paths'] != [APK_PATH] or product_report['unrelated_differences']
                or product_report['release'] != RELEASE):
            raise ValueError(f'The {RELEASE} images did not pass readback')
        images['system'] = WORK / 'system.img'
        images['product'] = WORK / 'product.img'
        verified['system_a'] = system_report
        verified['product_a'] = product_report
        name = NAME.replace('-r2.zip', f'-{RELEASE}-marble-cutout.zip')
    if args.vendor_cgroups:
        from patch_dsu_r16_vendor import FILES, OUTPUT
        from prepare_dsu_r12_product import APK_PATH
        work = OUTPUT.parent
        vendor_report = json.loads((work / 'vendor-verification.json').read_text())
        product_report = json.loads((work / 'product-verification.json').read_text())
        if (vendor_report['modified_paths'] != sorted(FILES) or vendor_report['unrelated_differences']
                or product_report['modified_paths'] != [APK_PATH] or product_report['unrelated_differences']
                or product_report['release'] != 'r16'):
            raise ValueError('The r16 images did not pass readback')
        images['vendor'] = OUTPUT
        images['product'] = work / 'product.img'
        verified['vendor_a'] = vendor_report
        verified['product_a'] = product_report
        name = NAME.replace('-r2.zip', '-r16-vendor-cgroups.zip')
    build_or_verify(args.output_dir, args.verify, images, verified, name)


def archive_report(path, verified, name):
    with path.open('rb') as stream:
        before = os.fstat(stream.fileno())
        records = check_archive(stream, verified)
        stream.seek(0)
        archive_digest = hashlib.file_digest(stream, 'sha256').hexdigest()
        after = os.fstat(stream.fileno())
        if (before.st_size, before.st_mtime_ns, before.st_ctime_ns) != (
                after.st_size, after.st_mtime_ns, after.st_ctime_ns):
            raise ValueError(f'Archive changed during validation: {path}')
    return {'archive': name, 'archive_bytes': after.st_size, 'sha256': archive_digest,
            'readonly_partition_bytes': sum(row['bytes'] for row in records.values()), 'entries': records}


def _publish_pair(archive_path, pending_report, output, sidecar):
    # 仅在最终检查和改名期间互斥，校验和打包可以并行。
    fd = os.open(output.parent, os.O_RDONLY | os.O_DIRECTORY)
    try:
        fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        for path in (output, sidecar):
            if path.exists() or path.is_symlink():
                raise FileExistsError(path)
        staged = pending_report.stat()
        pending_report.replace(sidecar)
        try:
            archive_path.replace(output)
        except BaseException:
            if not output.exists() and sidecar.exists() and os.path.samestat(staged, sidecar.lstat()):
                sidecar.unlink()
            raise
    finally:
        os.close(fd)


def build_or_verify(output_dir, verify, images, verified, name):
    directory = output_dir.resolve()
    directory.mkdir(exist_ok=True, parents=True)
    output = directory / name
    sidecar = directory / f'{output.stem}.verification.json'
    if verify:
        if name.endswith('-trial.zip') and not sidecar.is_file():
            raise FileNotFoundError(sidecar)
        report = archive_report(output, verified, name)
        if ((name.endswith('-trial.zip') or sidecar.exists())
                and json.loads(sidecar.read_text(encoding='utf-8')) != report):
            raise ValueError(f'Archive differs from its published verification report: {sidecar}')
    else:
        for path in (output, sidecar):
            if path.exists() or path.is_symlink():
                raise FileExistsError(path)
        with TemporaryDirectory(dir=directory, prefix='.dsu-build-') as staging:
            archive_path = Path(staging) / name
            with zipfile.ZipFile(archive_path, 'x', compression=zipfile.ZIP_STORED, allowZip64=True) as archive:
                for partition, image in images.items():
                    archive.write(image, arcname=partition + '.img')
                    print(f'Packed {partition}.img', flush=True)
            report = archive_report(archive_path, verified, name)
            pending_report = Path(staging) / sidecar.name
            pending_report.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
            _publish_pair(archive_path, pending_report, output, sidecar)
    print(f'{output} ({report["archive_bytes"]:,} bytes)\nSHA-256 {report["sha256"]}')


if __name__ == '__main__':
    main()
