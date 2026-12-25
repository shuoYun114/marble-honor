#!/usr/bin/env python3
"""Build the offline r18 camera product TAR from the pinned r17 product TAR."""

import argparse
from hashlib import file_digest, sha256
from io import BytesIO
import json
import os
from pathlib import Path
from shutil import copyfile
import tarfile
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from inspect_dsu_inputs import CHUNK_SIZE, ROOT, parse_manifest_dump

WORK = ROOT / 'work/dsu'
PRODUCT_SOURCE = WORK / 'r17/product.tar'
PRODUCT_SHA256 = '52eb1c071ec5843b4929c7377120e3de8f14a2b2b554c2722f86e8c2d6fef3e7'
CAMERA_SOURCE = WORK / 'r17/a33-MiuiCamera.apk'
CAMERA_SHA256 = 'b2ac56cd3f96c92e3754c1a39d14c0820466ce26587e4cc13242930dc2b4d4aa'
ALLOWLIST_SOURCE = WORK / 'camera-reference/a33-camera-permissions.xml'
ALLOWLIST_SHA256 = '10bc279ef00250ef425a6bbebc47ea95148c75d8e7fcb23e84e16c42742869f7'
FRAMEWORK_SOURCE = WORK / 'camera-reference/r16-framework-manifest.txt'
FRAMEWORK_SHA256 = 'f572db6116e135af98b9b2eef03ea08c62fa44f29c647a2384e46fe60cb0ec61'
OUTPUT = WORK / 'r18/camera-product.tar'

PACKAGE = 'com.android.camera'
CAMERA_DIR = 'priv-app/MiuiCamera'
CAMERA_APK = f'{CAMERA_DIR}/MiuiCamera.apk'
ALLOWLIST_PATH = 'etc/permissions/privapp-permissions-miuicamera.xml'
ADDED_PATHS = (CAMERA_DIR, CAMERA_APK, ALLOWLIST_PATH)
SYSTEM_LABEL = 'u:object_r:system_file:s0'
SELINUX_HEADERS = {key: SYSTEM_LABEL for key in ('RHT.security.selinux', 'SCHILY.xattr.security.selinux')}
PROTECTION_FLAG_PRIVILEGED = 0x10


def require_digest(actual, expected, source):
    if actual != expected:
        raise ValueError(f'{source}: SHA-256 {actual} does not match {expected}')


def read_pinned_text(path, digest):
    content = path.read_bytes()
    require_digest(sha256(content).hexdigest(), digest, path)
    return content.decode('utf-8-sig')


def camera_allowlist(donor_xml, manifest_dump):
    if '<!DOCTYPE' in donor_xml:
        raise ValueError('Unexpected DOCTYPE in the donor allowlist')
    donor = ET.fromstring(donor_xml)
    blocks = donor.findall(f'privapp-permissions[@package="{PACKAGE}"]')
    if donor.tag != 'permissions' or len(blocks) != 1:
        raise ValueError(f'Expected one donor allowlist for {PACKAGE}')
    requested = []
    for entry in blocks[0]:
        name = entry.get('name')
        if entry.tag != 'permission' or not name or name in requested:
            raise ValueError(f'Unexpected or duplicate donor camera permission: {name}')
        requested.append(name)

    protection_levels = {}
    for permission in parse_manifest_dump(manifest_dump).findall('permission'):
        name = permission.get('name')
        if not name or name in protection_levels:
            raise ValueError(f'Missing or duplicate framework permission name: {name}')
        protection_levels[name] = permission.get('protectionLevel', '0')

    included, excluded = [], []
    for name in requested:
        flag = int(protection_levels.get(name, '0'), 0)
        if not 0 <= flag <= 0xffffffff:
            raise ValueError(f'Invalid framework protectionLevel for {name}')
        (included if flag & PROTECTION_FLAG_PRIVILEGED else excluded).append(name)
    if not included:
        raise ValueError(f'No privileged donor permissions found for {PACKAGE}')

    result = ET.Element('permissions')
    block = ET.SubElement(result, 'privapp-permissions', package=PACKAGE)
    for name in included:
        ET.SubElement(block, 'permission', name=name)
    ET.indent(result, space='    ')
    content = ET.tostring(result, encoding='utf-8', xml_declaration=True) + b'\n'
    return content, included, excluded


def archive_paths(members):
    paths = {}
    for member in members:
        path = member.name.removeprefix('./')
        if path != '.' and ('\\' in path or any(part in ('', '.', '..') for part in path.split('/'))):
            raise ValueError(f'Unexpected TAR path: {member.name!r}')
        if path in paths:
            raise ValueError(f'Duplicate TAR path: {path}')
        paths[path] = member
    return paths


def base_records(pending):
    with tarfile.open(pending, 'r:') as archive:
        paths = archive_paths(archive.getmembers())
        for path in ('priv-app', 'etc', 'etc/permissions'):
            if path not in paths or not paths[path].isdir():
                raise ValueError(f'Missing product TAR directory: {path}')
        for path in paths:
            if path in ADDED_PATHS or path.startswith(f'{CAMERA_DIR}/'):
                raise ValueError(f'Product TAR already contains a camera path: {path}')
        return paths, archive.offset


def member_for(path, size=None):
    member = tarfile.TarInfo(f'./{path}')
    member.mtime = 1533657660
    member.pax_headers = SELINUX_HEADERS.copy()
    if size is None:
        member.type = tarfile.DIRTYPE
        member.mode = 0o755
    else:
        member.mode = 0o644
        member.size = size
    return member


def prefix_digest(path, length):
    digest = sha256()
    with path.open('rb') as stream:
        while length:
            block = stream.read(min(length, CHUNK_SIZE))
            if not block:
                raise ValueError(f'Truncated TAR entries in {path}')
            length -= len(block)
            digest.update(block)
    return digest.hexdigest()


def verify_candidate(pending, source_paths, source_end, source_records_sha, additions, payload_digests):
    require_digest(prefix_digest(pending, source_end), source_records_sha, 'Retained r17 TAR records')
    with tarfile.open(pending, 'r:') as archive:
        paths = archive_paths(archive.getmembers())
        if list(paths) != [*source_paths, *ADDED_PATHS] or paths[CAMERA_DIR].offset != source_end:
            raise ValueError('Unexpected candidate TAR records')
        for path, expected in zip(ADDED_PATHS, additions):
            actual = paths[path]
            expected_info = expected.get_info()
            # tarfile calculates the header checksum on write and checks it on read.
            expected_info['chksum'] = actual.chksum
            if actual.get_info() != expected_info or actual.pax_headers != expected.pax_headers:
                raise ValueError(f'Unexpected candidate TAR metadata for {path}')
            if path in payload_digests:
                with archive.extractfile(actual) as stream:
                    require_digest(file_digest(stream, 'sha256').hexdigest(), payload_digests[path], path)


def stage_camera_product():
    donor = read_pinned_text(ALLOWLIST_SOURCE, ALLOWLIST_SHA256)
    framework = read_pinned_text(FRAMEWORK_SOURCE, FRAMEWORK_SHA256)
    allowlist, permissions, excluded = camera_allowlist(donor, framework)

    OUTPUT.parent.mkdir(parents=True, exist_ok=True)
    with CAMERA_SOURCE.open('rb') as apk, TemporaryDirectory(dir=OUTPUT.parent) as staging:
        require_digest(file_digest(apk, 'sha256').hexdigest(), CAMERA_SHA256, CAMERA_SOURCE)
        apk.seek(0)
        pending = Path(staging) / OUTPUT.name
        copyfile(PRODUCT_SOURCE, pending)
        with pending.open('rb') as stream:
            require_digest(file_digest(stream, 'sha256').hexdigest(), PRODUCT_SHA256, PRODUCT_SOURCE)
        source_paths, source_end = base_records(pending)
        records_sha = prefix_digest(pending, source_end)

        camera_size = os.fstat(apk.fileno()).st_size
        additions = (member_for(CAMERA_DIR), member_for(CAMERA_APK, camera_size),
                     member_for(ALLOWLIST_PATH, len(allowlist)))
        # Append after the last base entry to retain its original PAX headers and data blocks.
        with tarfile.open(pending, 'a', format=tarfile.PAX_FORMAT, copybufsize=CHUNK_SIZE) as archive:
            archive.addfile(additions[0])
            archive.addfile(additions[1], apk)
            archive.addfile(additions[2], BytesIO(allowlist))
        verify_candidate(pending, source_paths, source_end, records_sha, additions,
                         {CAMERA_APK: CAMERA_SHA256, ALLOWLIST_PATH: sha256(allowlist).hexdigest()})
        with pending.open('r+b') as stream:
            candidate_sha = file_digest(stream, 'sha256').hexdigest()
            os.fsync(stream.fileno())
        pending.replace(OUTPUT)

    return {'release': 'r18', 'output': str(OUTPUT), 'sha256': candidate_sha,
            'r17_product_sha256': PRODUCT_SHA256, 'camera_sha256': CAMERA_SHA256,
            'donor_allowlist_sha256': ALLOWLIST_SHA256, 'r16_framework_manifest_sha256': FRAMEWORK_SHA256,
            'added_paths': list(ADDED_PATHS), 'permissions': permissions, 'excluded_permissions': excluded}


def main():
    argparse.ArgumentParser(description=__doc__).parse_args()
    print(json.dumps(stage_camera_product(), indent=2))


if __name__ == '__main__':
    main()
