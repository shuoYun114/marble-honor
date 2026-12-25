"""Build the r17 product tar from the r16 baseline and approved replacements."""
from hashlib import file_digest, sha256
from io import BytesIO
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from xml.etree import ElementTree as ET

from build_about_overlay import PORT_INFO_PATH, PORT_MAP_PATH, SETTINGS_SHA256
from prepare_dsu_r10_product import APK_PATH as REFRESH_PATH
from prepare_dsu_r12_product import APK_PATH as ABOUT_PATH
from prepare_dsu_r13_product import PAIR_PATH
from prepare_dsu_r14_product import APK_PATH as CARRIER_PATH
from prepare_dsu_r7_product import PANEL_PATHS, ROOT

RELEASE = 'r17'
WORK = ROOT / 'work/dsu' / RELEASE
BASELINE = ROOT / 'work/dsu/r16'
SOURCE = BASELINE / 'product.tar'
ASSETS = {
    ABOUT_PATH: WORK / 'about/MarblePortAbout.apk',
    REFRESH_PATH: WORK / 'refresh/MarbleRefreshRate.apk',
    CARRIER_PATH: WORK / 'carrier/MarbleCarrierDefaults.apk',
    PAIR_PATH: WORK / 'pairing/MarbleBluetoothPair.apk',
}
DISPLAY_DPI = 392
PRODUCT_PROP = 'etc/build.prop'
APNS_PATH = 'etc/apns-conf.xml'
APNS_SOURCE_PATH = '/system/etc/apns-conf.xml'
APNS_SOURCE = WORK / 'a33-apns-conf.xml'
APNS_SHA256 = 'e099b9238fb9ae65236f60a13ed1bfd48b837c33aeebabd097a4190080a1b2ab'
APNS_LABEL = 'u:object_r:system_file:s0'
APNS_VERSION = '8'
APNS_COUNT = 3833
REPLACED_PATHS = {*ASSETS, *PANEL_PATHS, PRODUCT_PROP}
MODIFIED_PATHS = sorted(REPLACED_PATHS | {APNS_PATH})
DEX_PATHS = (REFRESH_PATH, CARRIER_PATH, PAIR_PATH)
EXECUTABLE_SOURCES = {
    REFRESH_PATH: ('refresh-rate', ('RefreshApplication.java', 'RefreshPolicy.java')),
    CARRIER_PATH: ('carrier-defaults', ('CarrierDefaults.java', 'CarrierPolicy.java')),
    PAIR_PATH: ('bluetooth-pair', ('PairActivity.java',)),
}


def executable_source_hashes(apk_path):
    directory, java_files = EXECUTABLE_SOURCES[apk_path]
    source_dir = ROOT / directory
    return {name: sha256((source_dir / name).read_bytes()).hexdigest()
            for name in ('AndroidManifest.xml', *java_files)}


def executable_build_record(apk_path, content):
    return {'apk_sha256': sha256(content).hexdigest(),
            'sources_sha256': executable_source_hashes(apk_path)}


def about_build_record(content):
    return {'release': RELEASE, 'settings_sha256': SETTINGS_SHA256,
            'apk_sha256': sha256(content).hexdigest()}


def verify_r16_image(image):
    report = json.loads((BASELINE / 'product-verification.json').read_text())
    if (report['release'] != 'r16' or report['modified_paths'] != [ABOUT_PATH]
            or report['unrelated_differences'] != []):
        raise ValueError('The r16 product readback did not record the expected change')
    if image.stat().st_size != report['bytes']:
        raise ValueError('The r16 product image size differs from its readback report')
    with image.open('rb') as stream:
        if file_digest(stream, 'sha256').hexdigest() != report['sha256']:
            raise ValueError('The r16 product image SHA-256 differs from its readback report')


def read_replacements():
    replacements = {}
    for path, asset in ASSETS.items():
        content = asset.read_bytes()
        if path in EXECUTABLE_SOURCES:
            record = asset.with_suffix('.sources.json')
            if (not record.is_file()
                    or json.loads(record.read_text(encoding='utf-8')) != executable_build_record(path, content)):
                raise ValueError(f'Rebuild {asset.name} from the current sources')
        if path == ABOUT_PATH:
            record = asset.with_suffix('.build.json')
            if not record.is_file() or json.loads(record.read_text(encoding='utf-8')) != about_build_record(content):
                raise ValueError(f'Rebuild {asset.name} with --component about')
        with ZipFile(BytesIO(content)) as apk:
            required = {'AndroidManifest.xml'}
            if path in DEX_PATHS:
                required.add('classes.dex')
            if path == ABOUT_PATH:
                required.update((PORT_INFO_PATH, PORT_MAP_PATH))
            if not required.issubset(apk.namelist()):
                raise ValueError(f'Missing APK entries in {asset}: {sorted(required - set(apk.namelist()))}')
        replacements[path] = content
    return replacements


def patch_display_density(path, content):
    if path == PRODUCT_PROP:
        key = b'ro.sf.lcd_density'
        lines = content.splitlines(keepends=True)
        matches = [index for index, line in enumerate(lines) if line.partition(b'=')[0].strip() == key]
        if len(matches) > 1:
            raise ValueError(f'Duplicate display density in {path}')
        setting = key + b'=' + str(DISPLAY_DPI).encode()
        if matches:
            index = matches[0]
            lines[index] = setting + lines[index][len(lines[index].rstrip(b'\r\n')):]
            return b''.join(lines)
        newline = b'\r\n' if b'\r\n' in content else b'\n'
        separator = newline if content and not content.endswith(b'\n') else b''
        return content + separator + setting + newline
    if path not in PANEL_PATHS:
        raise ValueError(f'Unexpected display configuration path: {path}')
    root = ET.fromstring(content)
    if root.tag != 'displayConfiguration' or root.find('densityMapping') is not None:
        raise ValueError(f'Unexpected density mapping input in {path}')
    opening = b'<displayConfiguration>'
    if content.count(opening) != 1:
        raise ValueError(f'Expected one unqualified display configuration in {path}')
    newline = b'\r\n' if b'\r\n' in content else b'\n'
    mapping = newline.join((
        b'    <densityMapping>', b'        <density>', b'            <width>1080</width>',
        b'            <height>2400</height>', f'            <density>{DISPLAY_DPI}</density>'.encode(),
        b'        </density>', b'    </densityMapping>',
    ))
    return content.replace(opening, opening + newline + mapping, 1)


def apns_record(content):
    digest = sha256(content).hexdigest()
    if digest != APNS_SHA256:
        raise ValueError('APN configuration does not match the pinned A3.3 donor')
    root = ET.fromstring(content)
    if (root.tag != 'apns' or root.get('version') != APNS_VERSION
            or len(root) != APNS_COUNT or any(row.tag != 'apn' for row in root)):
        raise ValueError('APN configuration has an unexpected schema version or row count')
    return {'sha256': digest, 'version': APNS_VERSION, 'count': len(root)}


def apns_tar_member(content):
    member = tarfile.TarInfo(f'./{APNS_PATH}')
    member.mode = 0o644
    member.mtime = 1533657660
    member.size = len(content)
    member.pax_headers = {'RHT.security.selinux': APNS_LABEL,
                          'SCHILY.xattr.security.selinux': APNS_LABEL}
    return member


def main():
    replacements = read_replacements()
    apns = APNS_SOURCE.read_bytes()
    apns_record(apns)
    pending_paths = REPLACED_PATHS.copy()
    with TemporaryDirectory(dir=WORK) as staging:
        pending = Path(staging) / 'product.tar'
        with tarfile.open(SOURCE, 'r|') as before:
            with tarfile.open(pending, 'w|', format=tarfile.PAX_FORMAT) as after:
                for member in before:
                    path = member.name.removeprefix('./')
                    if path == APNS_PATH:
                        raise ValueError(f'The r16 tar already contains {APNS_PATH}')
                    if path not in REPLACED_PATHS:
                        after.addfile(member, before.extractfile(member) if member.isfile() else None)
                        continue
                    if path not in pending_paths or not member.isfile():
                        raise ValueError(f'Expected exactly one regular file in the r16 tar at {path}')
                    pending_paths.remove(path)
                    original = before.extractfile(member).read()
                    content = replacements[path] if path in ASSETS else patch_display_density(path, original)
                    if original == content:
                        raise ValueError(f'The r17 file must differ from r16 at {path}')
                    member.size = len(content)
                    member.pax_headers.pop('size', None)
                    after.addfile(member, BytesIO(content))
                after.addfile(apns_tar_member(apns), BytesIO(apns))
        if pending_paths:
            raise ValueError(f'Missing files in the r16 tar: {sorted(pending_paths)}')
        pending.replace(WORK / 'product.tar')


if __name__ == '__main__':
    main()
