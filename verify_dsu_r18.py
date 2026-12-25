"""Check the mounted r18 images against the mounted r17 release and the approved inputs."""
import argparse
from hashlib import file_digest, sha256
import json
import os
from pathlib import Path
import shutil
import stat
from tempfile import TemporaryDirectory

from inspect_dsu_inputs import image_identity
from prepare_dsu_r18 import ABOUT_PATH, AGP_PATH, WORK, about_apk
from stage_a33_camera import (ADDED_PATHS, ALLOWLIST_PATH, ALLOWLIST_SHA256, ALLOWLIST_SOURCE,
                             CAMERA_APK, CAMERA_DIR, CAMERA_SHA256, FRAMEWORK_SHA256,
                             FRAMEWORK_SOURCE, SYSTEM_LABEL, camera_allowlist, read_pinned_text)
from stage_r18_agp import patch_agp_config
from verify_bridge import compare_structure, inventory


def verify_paths(partition, before, after, release='r18'):
    old = inventory(before, full_metadata=True)
    new = inventory(after, full_metadata=True)
    return verify_inventories(partition, before, after, release, old, new)


def verify_inventories(partition, before, after, release, old, new):
    """挂载回读和离线预检共用同一套逐项差异检查。"""
    from stage_r47_system import RELEASES as r47_releases
    removed = []
    r49_releases = ('r49-touch', 'r49-sim')
    if release in ('r46', 'r46-avatar', 'r46-compat', *r47_releases, 'r48-blur', *r49_releases,
                   'r50-tree', 'r51-card', 'r52-daily', 'r53-stability', 'daily-stability',
                   'display-recovery', 'r54-display', 'radio-recovery', 'r55-recovery', 'touch-sync', 'r56-touch',
                   'r57-carrier', 'r58-background', 'freezer-commit', 'radio-touch', 'radio-touch-ims') and partition == 'system':
        if release in ('radio-touch', 'radio-touch-ims'):
            from preflight_radio_touch import system_plan
        elif release == 'freezer-commit':
            from preflight_freezer_commit import system_plan
        elif release == 'r58-background':
            from stage_r58_system import system_plan
        elif release == 'r57-carrier':
            from stage_r57_system import system_plan
        elif release == 'r56-touch':
            from stage_r56_system import system_plan
        elif release == 'touch-sync':
            from preflight_touch_sync import system_plan
        elif release == 'r55-recovery':
            from stage_r55_system import system_plan
        elif release == 'radio-recovery':
            from preflight_radio import system_plan
        elif release == 'r54-display':
            from stage_r54_system import system_plan
        elif release == 'display-recovery':
            from preflight_display import system_plan
        elif release == 'r53-stability':
            from stage_r53_system import system_plan
        elif release == 'daily-stability':
            from preflight_stability import system_plan
        elif release == 'r52-daily':
            from stage_r52_system import system_plan
        elif release == 'r51-card':
            from stage_r51_system import system_plan
        elif release == 'r50-tree':
            from stage_r50_system import JAR, check_jar, system_plan
            check_jar((before / JAR).read_bytes())
            check_jar((after / JAR).read_bytes())
        elif release in r49_releases:
            from stage_r49_system import system_plan
        elif release == 'r48-blur':
            from stage_r48_system import system_plan
        elif release in r47_releases:
            from stage_r47_system import system_plan
        else:
            from stage_r46_system import system_plan
        transforms, pins = system_plan(release)

        expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in transforms.items()}
        if expected != pins:
            raise ValueError(f'{release} system 补丁摘要与锁定值不符')
        changed, added = sorted(expected), []
        if differences := compare_structure(before, after):
            raise ValueError(f'{release} 硬链接或设备号变化：{differences[:20]}')
    elif release == 'r31' and partition == 'vendor':
        from stage_r31_cpuset_boost import ODDO_PATH, TARGET_PATH, patch_init_oddo, patch_init_target

        transforms = {ODDO_PATH: patch_init_oddo, TARGET_PATH: patch_init_target}
        expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in transforms.items()}
        changed, added = sorted(expected), []
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected vendor hard links or device numbers: {differences[:20]}')
    elif release == 'r30' and partition == 'vendor':
        from stage_r30_ric import BIN_PATH, patch_ric

        expected = {BIN_PATH: sha256(patch_ric((before / BIN_PATH).read_bytes())).hexdigest()}
        changed, added = [BIN_PATH], []
    elif release == 'r28' and partition == 'system_ext':
        from stage_r28_camera_jni import LABELS, payloads

        expected = {path: sha256(data).hexdigest() for path, data in payloads().items()}
        changed, added = [], sorted(expected)
        for path in added:
            if path not in new:
                raise ValueError(f'Missing camera dependency at {path}')
            mode, uid, gid, _, attrs = new[path][:5]
            label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
            if (mode, uid, gid) != (stat.S_IFREG | 0o644, 0, 0) or label != LABELS[path].encode():
                raise ValueError(f'Invalid r28 camera dependency metadata at {path}')
    elif release in ('r36', 'r37') and partition == 'system':
        if release == 'r36':
            from stage_r36_agp_game_fps import patch_game_fps as patch_agp
        else:
            from stage_r37_agp_smooth_switch import patch_smooth_switch as patch_agp

        expected = {AGP_PATH: sha256(patch_agp((before / AGP_PATH).read_bytes())).hexdigest()}
        changed, added = [AGP_PATH], []
        for entries in (old, new):
            label = bytes.fromhex(entries[AGP_PATH][4].get('security.selinux', '')).rstrip(b'\0')
            if label != b'u:object_r:system_file:s0':
                raise ValueError(f'Unexpected SELinux label at {AGP_PATH}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected system hard links or device numbers: {differences[:20]}')
    elif release == 'r35' and partition == 'system':
        from stage_r35_dex2oat import PROFILE_PATH, patch_profiles

        expected = {PROFILE_PATH: sha256(patch_profiles((before / PROFILE_PATH).read_bytes())).hexdigest()}
        changed, added = [PROFILE_PATH], []
        for entries in (old, new):
            label = bytes.fromhex(entries[PROFILE_PATH][4].get('security.selinux', '')).rstrip(b'\0')
            if label != b'u:object_r:task_profiles_file:s0':
                raise ValueError(f'Unexpected SELinux label at {PROFILE_PATH}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected system hard links or device numbers: {differences[:20]}')
    elif release == 'r34' and partition == 'system':
        from stage_r34_virtual_keyboard import INIT_PATH, patch_init

        expected = {INIT_PATH: sha256(patch_init((before / INIT_PATH).read_bytes())).hexdigest()}
        changed, added = [INIT_PATH], []
        for entries in (old, new):
            label = bytes.fromhex(entries[INIT_PATH][4].get('security.selinux', '')).rstrip(b'\0')
            if label != b'u:object_r:system_file:s0':
                raise ValueError(f'Unexpected SELinux label at {INIT_PATH}')
        profile_path = after / 'system/etc/task_profiles.json'
        profiles = json.loads(profile_path.read_bytes())['Profiles']
        if [p['Actions'] for p in profiles if p['Name'] == 'ServiceCapacityLow'] != [[{
            'Name': 'JoinCgroup', 'Params': {'Controller': 'cpuset', 'Path': 'system-background'},
        }]]:
            raise ValueError('ServiceCapacityLow must join the system-background cpuset')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected system hard links or device numbers: {differences[:20]}')
    elif release == 'r40' and partition == 'system':
        from stage_r40_system import (
            ADDED_DIRS, ADDED_FILES, DEFAULT_ICONS_PATH, EXPECTED_ADDED_SHA256,
            EXPECTED_MODIFIED_SHA256, REFRESH_RC_PATH, REFRESH_SCRIPT_PATH,
            SHADOW_HWT_PATH, SYSTEM_LABEL, TRANSFORMS, extract_default_theme_icons,
        )

        expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in TRANSFORMS.items()}
        if expected != EXPECTED_MODIFIED_SHA256:
            raise ValueError('r40 modified system payloads do not match their release pins')
        icons = extract_default_theme_icons((before / SHADOW_HWT_PATH).read_bytes())
        expected[DEFAULT_ICONS_PATH] = sha256(icons).hexdigest()
        expected[REFRESH_SCRIPT_PATH] = EXPECTED_ADDED_SHA256[REFRESH_SCRIPT_PATH]
        expected[REFRESH_RC_PATH] = EXPECTED_ADDED_SHA256[REFRESH_RC_PATH]
        if {k: expected[k] for k in EXPECTED_ADDED_SHA256} != EXPECTED_ADDED_SHA256:
            raise ValueError('r40 added system payloads do not match their release pins')
        changed = sorted(TRANSFORMS)
        added = sorted((*ADDED_DIRS, *ADDED_FILES))
        for path in changed:
            for entries in (old, new):
                label = bytes.fromhex(entries[path][4].get('security.selinux', '')).rstrip(b'\0')
                if label != SYSTEM_LABEL.encode():
                    raise ValueError(f'Unexpected SELinux label at {path}')
        for path in ADDED_DIRS:
            if path not in new:
                raise ValueError(f'Missing r40 system directory {path}')
            mode, uid, gid, _, attrs = new[path][:5]
            label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
            if (mode, uid, gid) != (stat.S_IFDIR | 0o755, 0, 0) or label != SYSTEM_LABEL.encode():
                raise ValueError(f'Unexpected r40 directory metadata at {path}')
        for path, (fmode, fgid) in ADDED_FILES.items():
            if path not in new:
                raise ValueError(f'Missing r40 system file {path}')
            mode, uid, gid, _, attrs = new[path][:5]
            label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
            if (mode, uid, gid) != (stat.S_IFREG | fmode, 0, fgid) or label != SYSTEM_LABEL.encode():
                raise ValueError(f'Unexpected r40 file metadata at {path}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected system hard links or device numbers: {differences[:20]}')
    elif release == 'r40' and partition == 'vendor':
        from stage_r40_vendor_bt import EXPECTED_SHA256, TRANSFORMS

        expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in TRANSFORMS.items()}
        if expected != EXPECTED_SHA256:
            raise ValueError('r40 vendor payloads do not match their release pins')
        changed, added = sorted(TRANSFORMS), []
        for path in changed:
            for entries in (old, new):
                if not entries[path][4].get('security.selinux'):
                    raise ValueError(f'Missing expected SELinux label at {path}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected vendor hard links or device numbers: {differences[:20]}')
    elif release == 'r45' and partition == 'vendor':
        from stage_r45_vendor import EXPECTED_MODIFIED_SHA256, TRANSFORMS

        changed, added = sorted(TRANSFORMS), []
        modified = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in TRANSFORMS.items()}
        if modified != EXPECTED_MODIFIED_SHA256:
            raise ValueError('r45 modified vendor payloads do not match their release pins')
        expected = dict(EXPECTED_MODIFIED_SHA256)
    elif release == 'r45' and partition == 'product':
        from stage_r45_product import (
            ABOUT_R45_PATH, EXPECTED_ADDED_SHA256, EXPECTED_MODIFIED_SHA256,
            PANEL_PATHS, PROP_PATH, patch_panel_459, patch_prop_459,
        )

        changed = sorted(EXPECTED_MODIFIED_SHA256)
        added = sorted(EXPECTED_ADDED_SHA256)
        modified = {path: sha256(patch_panel_459(path, (before / path).read_bytes())).hexdigest()
                    for path in PANEL_PATHS}
        modified[PROP_PATH] = sha256(patch_prop_459((before / PROP_PATH).read_bytes())).hexdigest()
        if modified != EXPECTED_MODIFIED_SHA256:
            raise ValueError('r45 modified product payloads do not match their release pins')
        if ABOUT_R45_PATH not in new:
            raise ValueError(f'Missing r45 product overlay {ABOUT_R45_PATH}')
        mode, uid, gid, _, attrs = new[ABOUT_R45_PATH][:5]
        label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
        if (mode, uid, gid) != (stat.S_IFREG | 0o644, 0, 0) or label != b'u:object_r:system_file:s0':
            raise ValueError(f'Unexpected r45 product overlay metadata at {ABOUT_R45_PATH}')
        expected = {**EXPECTED_MODIFIED_SHA256, **EXPECTED_ADDED_SHA256}
    elif release == 'r45' and partition == 'system':
        from stage_r45_system import (
            EXPECTED_MODIFIED_SHA256, SYSTEM_LABEL as R45_SYSTEM_LABEL, TRANSFORMS, relocated_ai_manifest,
        )

        reloc = relocated_ai_manifest()
        changed = sorted(TRANSFORMS)
        added = sorted((*reloc['added_dirs'], *reloc['added_files']))
        removed = sorted((*reloc['removed_dirs'], *reloc['removed_files']))
        modified = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in TRANSFORMS.items()}
        if modified != EXPECTED_MODIFIED_SHA256:
            raise ValueError('r45 modified system payloads do not match their release pins')
        for paths, entry_type, mode in ((reloc['added_dirs'], 'directory', stat.S_IFDIR | 0o755),
                                        (reloc['added_files'], 'file', stat.S_IFREG | 0o644)):
            for path in paths:
                if path not in new:
                    raise ValueError(f'Missing r45 system {entry_type} {path}')
                label = bytes.fromhex(new[path][4].get('security.selinux', '')).rstrip(b'\0')
                if new[path][:3] != (mode, 0, 0) or label != R45_SYSTEM_LABEL.encode():
                    raise ValueError(f'Unexpected r45 system {entry_type} metadata at {path}')
        expected = {
            **EXPECTED_MODIFIED_SHA256,
            **{path: meta['sha256'] for path, meta in reloc['added_files'].items()},
        }
    elif release == 'r44' and partition == 'vendor':
        from stage_r44_vendor import (
            ADDED_FILES, EXPECTED_ADDED_SHA256, EXPECTED_MODIFIED_SHA256,
            TRANSFORMS, VENDOR_FILE_LABEL,
        )

        expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in TRANSFORMS.items()}
        if expected != EXPECTED_MODIFIED_SHA256:
            raise ValueError('r44 modified vendor payloads do not match their release pins')
        expected.update(EXPECTED_ADDED_SHA256)
        changed = sorted(TRANSFORMS)
        added = sorted(ADDED_FILES)
        for path in changed:
            for entries in (old, new):
                label = bytes.fromhex(entries[path][4].get('security.selinux', '')).rstrip(b'\0')
                if label != VENDOR_FILE_LABEL.encode():
                    raise ValueError(f'Unexpected SELinux label {label!r} at {path}')
        for path, (fmode, fgid, flabel) in ADDED_FILES.items():
            if path not in new:
                raise ValueError(f'Missing r44 vendor file {path}')
            mode, uid, gid, _, attrs = new[path][:5]
            label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
            if (mode, uid, gid) != (stat.S_IFREG | fmode, 0, fgid) or label != flabel.encode():
                raise ValueError(f'Unexpected r44 vendor file metadata at {path}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected vendor hard links or device numbers: {differences[:20]}')
    elif release == 'r44' and partition == 'product':
        from stage_r44_product import EXPECTED_ADDED_SHA256

        expected = dict(EXPECTED_ADDED_SHA256)
        changed = []
        added = sorted(EXPECTED_ADDED_SHA256)
        for path in added:
            if path not in new:
                raise ValueError(f'Missing r44 product overlay {path}')
            mode, uid, gid, _, attrs = new[path][:5]
            label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
            if (mode, uid, gid) != (stat.S_IFREG | 0o644, 0, 0) or label != b'u:object_r:system_file:s0':
                raise ValueError(f'Unexpected r44 product overlay metadata at {path}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected product hard links or device numbers: {differences[:20]}')
    elif release == 'r44' and partition == 'system':
        from stage_r44_system import (
            EXPECTED_MODIFIED_SHA256, SYSTEM_LABEL, TRANSFORMS, load_ai_manifest,
        )

        expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in TRANSFORMS.items()}
        if expected != EXPECTED_MODIFIED_SHA256:
            raise ValueError('r44 modified system payloads do not match their release pins')
        ai_manifest = load_ai_manifest()
        added_dirs = ai_manifest['dirs']
        added_files = ai_manifest['files']
        for path, meta in added_files.items():
            expected[path] = meta['sha256']
        changed = sorted(TRANSFORMS)
        added = sorted((*added_dirs, *added_files))
        for path in changed:
            for entries in (old, new):
                label = bytes.fromhex(entries[path][4].get('security.selinux', '')).rstrip(b'\0')
                if label != SYSTEM_LABEL.encode():
                    raise ValueError(f'Unexpected SELinux label {label!r} at {path}')
        for path in added_dirs:
            if path not in new:
                raise ValueError(f'Missing r44 system directory {path}')
            mode, uid, gid, _, attrs = new[path][:5]
            label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
            if (mode, uid, gid) != (stat.S_IFDIR | 0o755, 0, 0) or label != SYSTEM_LABEL.encode():
                raise ValueError(f'Unexpected r44 system directory metadata at {path}')
        for path in added_files:
            if path not in new:
                raise ValueError(f'Missing r44 system file {path}')
            mode, uid, gid, _, attrs = new[path][:5]
            label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
            if (mode, uid, gid) != (stat.S_IFREG | 0o644, 0, 0) or label != SYSTEM_LABEL.encode():
                raise ValueError(f'Unexpected r44 system file metadata at {path}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected system hard links or device numbers: {differences[:20]}')
    elif release == 'r43' and partition == 'product':
        from stage_r43_product import EXPECTED_ADDED_SHA256

        expected = dict(EXPECTED_ADDED_SHA256)
        changed = []
        added = sorted(EXPECTED_ADDED_SHA256)
        for path in added:
            if path not in new:
                raise ValueError(f'Missing r43 product overlay {path}')
            mode, uid, gid, _, attrs = new[path][:5]
            label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
            if (mode, uid, gid) != (stat.S_IFREG | 0o644, 0, 0) or label != b'u:object_r:system_file:s0':
                raise ValueError(f'Unexpected r43 product overlay metadata at {path}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected product hard links or device numbers: {differences[:20]}')
    elif release == 'r43' and partition == 'system':
        from stage_r43_system import (
            ADDED_FILES, EXPECTED_ADDED_SHA256, EXPECTED_MODIFIED_SHA256,
            SYSTEM_LABEL, TRANSFORMS,
        )

        expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in TRANSFORMS.items()}
        if expected != EXPECTED_MODIFIED_SHA256:
            raise ValueError('r43 modified system payloads do not match their release pins')
        expected.update(EXPECTED_ADDED_SHA256)
        changed = sorted(TRANSFORMS)
        added = sorted(ADDED_FILES)
        for path in changed:
            for entries in (old, new):
                label = bytes.fromhex(entries[path][4].get('security.selinux', '')).rstrip(b'\0')
                if label != SYSTEM_LABEL.encode():
                    raise ValueError(f'Unexpected SELinux label {label!r} at {path}')
        for path, (fmode, fgid) in ADDED_FILES.items():
            if path not in new:
                raise ValueError(f'Missing r43 system file {path}')
            mode, uid, gid, _, attrs = new[path][:5]
            label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
            if (mode, uid, gid) != (stat.S_IFREG | fmode, 0, fgid) or label != SYSTEM_LABEL.encode():
                raise ValueError(f'Unexpected r43 system file metadata at {path}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected system hard links or device numbers: {differences[:20]}')
    elif release == 'r43' and partition == 'odm':
        from stage_r43_odm import EXPECTED_MODIFIED_SHA256, TRANSFORMS

        expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in TRANSFORMS.items()}
        if expected != EXPECTED_MODIFIED_SHA256:
            raise ValueError('r43 ODM payloads do not match their release pins')
        changed = sorted(TRANSFORMS)
        added = []
        for path in changed:
            for entries in (old, new):
                if not entries[path][4].get('security.selinux'):
                    raise ValueError(f'Missing expected SELinux label at {path}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected ODM hard links or device numbers: {differences[:20]}')
    elif release == 'r42' and partition == 'product':
        from stage_r42_product import EXPECTED_ADDED_SHA256

        expected = dict(EXPECTED_ADDED_SHA256)
        changed = []
        added = sorted(EXPECTED_ADDED_SHA256)
        for path in added:
            if path not in new:
                raise ValueError(f'Missing r42 product overlay {path}')
            mode, uid, gid, _, attrs = new[path][:5]
            label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
            if (mode, uid, gid) != (stat.S_IFREG | 0o644, 0, 0) or label != b'u:object_r:system_file:s0':
                raise ValueError(f'Unexpected r42 product overlay metadata at {path}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected product hard links or device numbers: {differences[:20]}')
    elif release == 'r42' and partition == 'system':
        from stage_r42_system import EXPECTED_MODIFIED_SHA256, SYSTEM_LABEL, TRANSFORMS

        expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in TRANSFORMS.items()}
        if expected != EXPECTED_MODIFIED_SHA256:
            raise ValueError('r42 modified system payload does not match its release pin')
        changed = sorted(TRANSFORMS)
        added = []
        for path in changed:
            for entries in (old, new):
                label = bytes.fromhex(entries[path][4].get('security.selinux', '')).rstrip(b'\0')
                if label != SYSTEM_LABEL.encode():
                    raise ValueError(f'Unexpected SELinux label {label!r} at {path}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected system hard links or device numbers: {differences[:20]}')
    elif release == 'r41' and partition == 'product':
        from stage_r41_product import (
            ABOUT_R41_PATH, ABOUT_R41_SHA256, EXPECTED_MODIFIED_SHA256, TRANSFORMS,
        )

        expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in TRANSFORMS.items()}
        if expected != EXPECTED_MODIFIED_SHA256:
            raise ValueError('r41 modified product payloads do not match their release pins')
        expected[ABOUT_R41_PATH] = ABOUT_R41_SHA256
        changed, added = sorted(TRANSFORMS), [ABOUT_R41_PATH]
        for path in changed:
            for entries in (old, new):
                if not entries[path][4].get('security.selinux'):
                    raise ValueError(f'Missing expected SELinux label at {path}')
        if ABOUT_R41_PATH not in new:
            raise ValueError(f'Missing r41 product overlay {ABOUT_R41_PATH}')
        mode, uid, gid, _, attrs = new[ABOUT_R41_PATH][:5]
        label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
        if (mode, uid, gid) != (stat.S_IFREG | 0o644, 0, 0) or label != b'u:object_r:system_file:s0':
            raise ValueError(f'Unexpected r41 product overlay metadata at {ABOUT_R41_PATH}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected product hard links or device numbers: {differences[:20]}')
    elif release == 'r41' and partition == 'system':
        from stage_r41_system import (
            ADDED_FILES, DEFAULT_DESC_PATH, EXPECTED_ADDED_SHA256,
            EXPECTED_MODIFIED_SHA256, SHADOW_HWT_PATH, SYSTEM_LABEL, TRANSFORMS,
            extract_default_theme_description,
        )

        expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in TRANSFORMS.items()}
        if expected != EXPECTED_MODIFIED_SHA256:
            raise ValueError('r41 modified system payloads do not match their release pins')
        desc = extract_default_theme_description((before / SHADOW_HWT_PATH).read_bytes())
        expected[DEFAULT_DESC_PATH] = sha256(desc).hexdigest()
        if {DEFAULT_DESC_PATH: expected[DEFAULT_DESC_PATH]} != EXPECTED_ADDED_SHA256:
            raise ValueError('r41 added system payload does not match its release pin')
        changed = sorted(TRANSFORMS)
        added = sorted(ADDED_FILES)
        for path in changed:
            for entries in (old, new):
                label = bytes.fromhex(entries[path][4].get('security.selinux', '')).rstrip(b'\0')
                if label != SYSTEM_LABEL.encode():
                    raise ValueError(f'Unexpected SELinux label {label!r} at {path}')
        for path, (fmode, fgid) in ADDED_FILES.items():
            if path not in new:
                raise ValueError(f'Missing r41 system file {path}')
            mode, uid, gid, _, attrs = new[path][:5]
            label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
            if (mode, uid, gid) != (stat.S_IFREG | fmode, 0, fgid) or label != SYSTEM_LABEL.encode():
                raise ValueError(f'Unexpected r41 file metadata at {path}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected system hard links or device numbers: {differences[:20]}')
    elif release == 'r40' and partition == 'odm':
        from stage_r40_odm_camera import PROFILE_PATCHED_SHA256, PROFILE_PATH, patch_profiles_60fps

        expected = {PROFILE_PATH: sha256(patch_profiles_60fps((before / PROFILE_PATH).read_bytes())).hexdigest()}
        if expected != {PROFILE_PATH: PROFILE_PATCHED_SHA256}:
            raise ValueError('r40 ODM payload does not match its release pin')
        changed, added = [PROFILE_PATH], []
        for entries in (old, new):
            if not entries[PROFILE_PATH][4].get('security.selinux'):
                raise ValueError(f'Missing expected SELinux label at {PROFILE_PATH}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected ODM hard links or device numbers: {differences[:20]}')
    elif release == 'r39' and partition == 'odm':
        from stage_r39_camera_profiles import PROFILE_PATH, patch_profiles

        expected = {PROFILE_PATH: sha256(patch_profiles((before / PROFILE_PATH).read_bytes())).hexdigest()}
        changed, added = [PROFILE_PATH], []
        for entries in (old, new):
            if not entries[PROFILE_PATH][4].get('security.selinux'):
                raise ValueError(f'Missing expected SELinux label at {PROFILE_PATH}')
        if differences := compare_structure(before, after):
            raise ValueError(f'Unexpected ODM hard links or device numbers: {differences[:20]}')
    elif release == 'r38' and partition == 'product':
        from stage_r38_display_product import ICON_PATH, ICON_SHA256, PAYLOAD_SHA256, TRANSFORMS

        expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()
                    for path, transform in TRANSFORMS.items()}
        expected[ICON_PATH] = ICON_SHA256
        if expected != PAYLOAD_SHA256:
            raise ValueError('r38 display payloads do not match their release pins')
        changed, added = sorted(TRANSFORMS), [ICON_PATH]
        if ICON_PATH not in new:
            raise ValueError('Missing r38 icon mask overlay')
        mode, uid, gid, _, attrs = new[ICON_PATH][:5]
        label = bytes.fromhex(attrs.get('security.selinux', '')).rstrip(b'\0')
        if (mode, uid, gid) != (stat.S_IFREG | 0o644, 0, 0) or label != b'u:object_r:system_file:s0':
            raise ValueError('Unexpected r38 icon mask overlay metadata')
    elif release == 'r33' and partition == 'product':
        from stage_r33_agp_default import PROP_PATH, patch_prop

        expected = {PROP_PATH: sha256(patch_prop((before / PROP_PATH).read_bytes())).hexdigest()}
        changed, added = [PROP_PATH], []
    elif release in ('r26', 'r29', 'r32'):
        if release == 'r26':
            from stage_r26_pairing import PAIR_PATH as path, product_payloads, verify_pairing_replacement as verify_replacement
        elif release == 'r29':
            from stage_r29_refresh_startup import REFRESH_PATH as path, product_payloads, verify_refresh_replacement as verify_replacement
        else:
            from stage_r32_refresh_replay import REFRESH_PATH as path, product_payloads, verify_refresh_replacement as verify_replacement
        payloads = product_payloads()
        verify_replacement((before / path).read_bytes(), payloads[path])
        expected = {path: sha256(content).hexdigest() for path, content in payloads.items()}
        changed = sorted(expected)
        added = []
    elif release in ('r21', 'r22', 'r23', 'r24', 'r25', 'r27', 'r28'):
        if partition == 'system':
            from stage_r25_panel_limit import AGP_PATH as path, patch_panel_limit as transform
            expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()}
        elif partition == 'system_ext':
            if release == 'r23':
                from stage_r23_iaware import INIT_PATH as path, patch_init as transform
            else:
                from stage_r24_camera_aux import PROP_PATH as path, patch_aux_camera as transform
            expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()}
        elif partition == 'vendor':
            if release == 'r21':
                from stage_r21_dolby import patch_audio_effects as transform
                path = 'etc/audio/sku_ukee/audio_effects.xml'
            elif release == 'r27':
                from stage_r27_camera_memcg import INIT_PATH as path, patch_init as transform
            else:
                from stage_r22_cpuset import INIT_PATH as path, patch_init as transform
            expected = {path: sha256(transform((before / path).read_bytes())).hexdigest()}
        else:
            expected = {ABOUT_PATH: sha256(about_apk(release)).hexdigest()}
        changed = sorted(expected)
        added = []
    elif release in ('r19', 'r20'):
        if partition == 'system':
            if release == 'r19':
                from prepare_dsu_r19_scheduling import INIT_PATH, patch_init
            else:
                from prepare_dsu_r20_cpu import INIT_PATH, patch_init
            expected = {INIT_PATH: sha256(patch_init((before / INIT_PATH).read_bytes())).hexdigest()}
        else:
            expected = {ABOUT_PATH: sha256(about_apk(release)).hexdigest()}
        changed = sorted(expected)
        added = []
    else:
        changed = [AGP_PATH] if partition == 'system' else [ABOUT_PATH]
        added = [] if partition == 'system' else sorted(ADDED_PATHS)
    if sorted(new.keys() - old.keys()) != added or sorted(old.keys() - new.keys()) != removed:
        raise ValueError(f'Unexpected {partition} image entry set')
    difference = sorted(path for path, value in old.items() if path in new and new[path] != value)
    if difference != changed:
        raise ValueError(f'Unexpected {partition} changes: {difference[:20]}')
    for path in changed:
        if old[path][:3] != new[path][:3] or old[path][4:] != new[path][4:]:
            raise ValueError(f'Metadata changed at {path}')
    if release == 'r18' and partition == 'system':
        expected = {AGP_PATH: sha256(patch_agp_config((before / AGP_PATH).read_bytes())).hexdigest()}
    elif release == 'r18':
        allowlist, _, _ = camera_allowlist(read_pinned_text(ALLOWLIST_SOURCE, ALLOWLIST_SHA256),
                                            read_pinned_text(FRAMEWORK_SOURCE, FRAMEWORK_SHA256))
        expected = {ABOUT_PATH: sha256(about_apk()).hexdigest(), CAMERA_APK: CAMERA_SHA256,
                    ALLOWLIST_PATH: sha256(allowlist).hexdigest()}
        for path in added:
            mode = (stat.S_IFDIR | 0o755) if path == CAMERA_DIR else (stat.S_IFREG | 0o644)
            label = bytes.fromhex(new[path][4].get('security.selinux', '')).rstrip(b'\0')
            if new[path][:3] != (mode, 0, 0) or label != SYSTEM_LABEL.encode():
                raise ValueError(f'Invalid camera entry metadata at {path}')
    for path, digest in expected.items():
        if new[path][3] != digest:
            raise ValueError(f'Incorrect {release} contents at {path}')
    result = {'release': release, 'base_paths_verified': len(old), 'modified_paths': changed,
              'added_paths': added, 'payload_sha256': expected}
    if removed:
        result['removed_paths'] = removed
    return result


def publish_r46(image, report, destination):
    """同一文件系统内发布完整目录，复制中断时不留下单独的报告或半个镜像。"""
    from inspect_dsu_inputs import verify_image

    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with TemporaryDirectory(dir=destination.parent, prefix='.r46-readback-') as tmp:
        pending = Path(tmp) / 'r46'
        pending.mkdir()
        saved = pending / 'system.img'
        shutil.copyfile(image, saved)
        verify_image(saved, 'r46 system', report['bytes'], report['sha256'])
        (pending / 'system-verification.json').write_text(
            json.dumps(report, indent=2) + '\n', encoding='utf-8')
        pending.rename(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('partition', choices=('system', 'product', 'vendor', 'system_ext', 'odm'))
    parser.add_argument('before', type=Path)
    parser.add_argument('after', type=Path)
    parser.add_argument('image', type=Path)
    parser.add_argument('identity')
    r46_releases = ('r46', 'r46-avatar', 'r46-compat')
    trials = ('r47-window', 'r48-blur', 'r49-sim', 'r50-tree', 'r51-card', 'r52-daily', 'r53-stability', 'r54-display', 'r55-recovery', 'r56-touch', 'r57-carrier', 'r58-background')
    mounted_releases = r46_releases + trials
    parser.add_argument('--release', choices=tuple(f'r{i}' for i in range(18, 46)) + mounted_releases, default='r18')
    parser.add_argument('--baseline-image', type=Path)
    parser.add_argument('--baseline-identity')
    parser.add_argument('--baseline-bytes', type=int)
    parser.add_argument('--baseline-sha256')
    parser.add_argument('--publish-r46', action='store_true')
    args = parser.parse_args()
    if args.publish_r46 and (args.release not in r46_releases or args.partition != 'system'):
        parser.error('--publish-r46 仅供 r46 system 回读使用')
    requires_baseline = args.release in mounted_releases or int(args.release[1:]) >= 31
    if requires_baseline and not all((args.baseline_image, args.baseline_identity,
                                                  args.baseline_bytes, args.baseline_sha256)):
        parser.error(f'{args.release} readback requires a verified baseline image and pin')
    secondary = {'r21': 'vendor', 'r22': 'vendor', 'r27': 'vendor', 'r23': 'system_ext', 'r24': 'system_ext', 'r28': 'system_ext'}.get(args.release, 'system')
    valid_partitions = ('product',) if args.release in ('r26', 'r29', 'r32', 'r33', 'r38') else ('product', secondary)
    if args.release in ('r30', 'r31'):
        valid_partitions = ('vendor',)
    if args.release in ('r34', 'r35', 'r36', 'r37') + mounted_releases:
        valid_partitions = ('system',)
    if args.release == 'r39':
        valid_partitions = ('odm',)
    if args.release == 'r40':
        valid_partitions = ('system', 'vendor', 'odm')
    if args.release in ('r41', 'r42'):
        valid_partitions = ('system', 'product')
    if args.release == 'r43':
        valid_partitions = ('system', 'product', 'odm')
    if args.release in ('r44', 'r45'):
        valid_partitions = ('system', 'product', 'vendor')
    if args.partition not in valid_partitions:
        parser.error(f'{args.partition} is not a modified partition in {args.release}')
    if args.release in mounted_releases:
        flags = os.ST_RDONLY | os.ST_NODEV | os.ST_NOSUID | os.ST_NOEXEC
        for root in (args.before, args.after):
            if not root.is_mount() or os.statvfs(root).f_flag & flags != flags:
                raise ValueError(f'需要只读、nodev、nosuid、noexec 挂载：{root}')
    report = verify_paths(args.partition, args.before, args.after, args.release)
    if args.release in mounted_releases:
        if report['base_paths_verified'] != 34035:
            raise ValueError('system 挂载回读路径数不符')
        report['mounted_readback'] = True
    with args.image.open('rb') as image:
        digest = file_digest(image, 'sha256').hexdigest()
        info = os.fstat(image.fileno())
        if ' '.join(map(str, image_identity(info))) != args.identity:
            raise ValueError(f'{args.partition} image changed during readback')
        report.update(bytes=info.st_size, sha256=digest)
    if requires_baseline:
        info = args.baseline_image.stat()
        if ' '.join(map(str, image_identity(info))) != args.baseline_identity:
            raise ValueError(f'Baseline {args.partition} image changed during readback')
        if info.st_size != args.baseline_bytes:
            raise ValueError(f'Baseline {args.partition} image size differs from the pin')
        report['baseline'] = dict(bytes=args.baseline_bytes, sha256=args.baseline_sha256)
    label = f'{args.partition}-verification.json'
    release_dir = WORK / args.release
    if args.release in ('r46-avatar', 'r46-compat', *trials):
        release_dir = WORK / f'{args.release}-trial'
    if args.release in trials:
        if args.release == 'r47-window':
            from preflight_r47 import expected_report, r47_baseline as baseline
        elif args.release == 'r48-blur':
            from preflight_r48 import baseline, expected_report
        elif args.release == 'r49-sim':
            from preflight_r49 import baseline, expected_report
        elif args.release == 'r50-tree':
            from preflight_r50 import baseline, expected_report
        elif args.release == 'r51-card':
            from preflight_r51 import baseline, expected_report
        elif args.release == 'r52-daily':
            from preflight_r52 import baseline, expected_report
        elif args.release == 'r53-stability':
            from preflight_r53 import baseline, expected_report
        elif args.release == 'r54-display':
            from preflight_r54 import baseline, expected_report
        elif args.release == 'r55-recovery':
            from preflight_r55 import baseline, expected_report
        elif args.release == 'r56-touch':
            from preflight_r56 import baseline, expected_report, WORK as local_work
            release_dir = local_work / f'{args.release}-trial'
        elif args.release == 'r57-carrier':
            from preflight_r57 import baseline, expected_report, WORK as local_work
            release_dir = local_work / f'{args.release}-trial'
        else:
            from preflight_r58 import baseline, expected_report, WORK as local_work
            release_dir = local_work / f'{args.release}-trial'
        if report != expected_report(baseline()[1]['system_a'], True):
            raise ValueError(f'{args.release} 实际挂载与候选摘要不符')
    if args.release in ('r49-sim', 'r50-tree', 'r51-card', 'r52-daily', 'r53-stability', 'r54-display', 'r55-recovery', 'r56-touch', 'r57-carrier', 'r58-background') and release_dir.exists():
        saved = release_dir / 'system.img'
        record = release_dir / label
        if (release_dir.is_symlink() or saved.is_symlink() or record.is_symlink()
                or not args.image.samefile(saved)):
            raise ValueError(f'复验必须挂载已发布的 {args.release} 镜像')
        if record.read_bytes() != (json.dumps(report, indent=2) + '\n').encode('utf-8'):
            raise ValueError(f'{args.release} 复验与已发布的挂载报告不一致')
    elif args.publish_r46 or args.release in trials:
        publish_r46(args.image, report, release_dir)
    else:
        with TemporaryDirectory(dir=release_dir) as directory:
            pending = Path(directory) / label
            pending.write_text(json.dumps(report, indent=2) + '\n', encoding='utf-8')
            pending.replace(release_dir / label)
    print(json.dumps(report, indent=2))


if __name__ == '__main__':
    main()
