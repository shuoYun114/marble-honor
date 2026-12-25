#!/usr/bin/env python3
"""Verify and inventory the pinned DSU inputs for inspect_dsu_inputs.sh."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import sys
import xml.etree.ElementTree as ET
from zipfile import BadZipFile, ZipFile


ROOT = Path(__file__).resolve().parent
BASE_PARTITIONS = ('system', 'product', 'system_ext', 'vendor', 'odm')
R16_REPORT = 'DSU/Marble_MagicOS11_11.0.0.117-Slim_DSU-r16-vendor-cgroups.verification.json'
CHUNK_SIZE = 4 << 20

COMPONENTS = {
    'camera': re.compile(
        r'leica|miuicamera|(?:^|/)(?:camera2?|opluscam(?:era)?|[\w.-]+camera)(?:/|\.apk$)|'
        r'camera[._-]provider|quickcamera|offlinecamera', re.I),
    'wallet': re.compile(
        r'wallet|m(?:l|iu)?ipay|xiaomipay|alipay|ifaa|soter|tsmclient|xiaomi[._-]?account|'
        r'rtmicloudsdk|com\.xiaomi\.micloud\.sdk', re.I),
    'nfc': re.compile(
        r'nfc|secure[._-]?element|esepowermanager|mifare|sn100t|\bpn(?:54|55|56|57|8)\w*', re.I),
    'qti_ims': re.compile(
        r'(?:^|[/_.-])ims(?:$|[./_-]|service|settings|rcs|datadaemon)|'
        r'(?:libims|lib-ims)|(?:qti|qualcomm|codeaurora).*ims|uce.?shim', re.I),
    'dolby': re.compile(
        r'dolby|dms[-_.]hal|^lib(?:(?:[hs]w)?dap|dms|swgamedap|swvqe)|'
        r'^lib.*(?:ddp|dax|dlb)|^audio[_-]effects.*\.(?:xml|conf)$|'
        r'(?:^|/)audioeffect(?:/|\.apk$)', re.I),
}
TA_SUFFIXES = {'.ta', '.tlbin', '.tabin'}
FIRMWARE_SUFFIXES = TA_SUFFIXES | {'.mdt', '.mbn', '.elf', '.bin'}
FIRMWARE_SPLIT = re.compile(r'\.b[0-9a-f]{2}')
AGP_NAME = re.compile(r'(?:^|[^a-z0-9]|^lib(?:hw|honor)?)agp', re.I)
AGP_CONFIGS = (b'agp_config.xml', b'agp_config_para.xml')
DISPLAY_BINARY = re.compile(
    r'surfaceflinger$|lib(?:surfaceflinger|displayengine|displayconfig|hwdisplay).*\.so$', re.I)
APK_NATIVE_LIB = re.compile(r'lib/[^/]+/[^/]+\.so')
LEICA_APK_SCAN_IMAGES = {'a33_system', 'a33_product', 'a33_system_ext'}
LEICA_APK_ENTRY = re.compile(r'leica', re.I)
IMS_PACKAGE = 'org.codeaurora.ims'
IMS_ACTIONS = {'android.telephony.ims.ImsService', 'android.telephony.ims.compat.ImsService'}
XMLTREE_ELEMENT = re.compile(r'^( *)E: ([\w.-]+)(?:\s|$)')
XMLTREE_ANDROID_ATTRIBUTE = re.compile(
    r'^ +A: (?:android:|https?://schemas\.android\.com/apk/res/android:)'
    r'([\w]+)(?:\(0x[0-9a-fA-F]+\))?=(.*)$')
XMLTREE_SPLIT_TARGET = re.compile(r'^ +A: (configForSplit)=(.*)$')
XMLTREE_STRING = re.compile(r'^"([^"\n]*)"(?: \(Raw: ".*"\))?$')
PERMISSION_XML_DIRS = {Path(root) / 'etc' / name for root in ('', 'system')
                       for name in ('permissions', 'sysconfig')}
PERMISSION_ALLOWLIST_TAGS = {'privapp-permissions', 'oem-permissions', 'signature-permissions'}


def load_json(path):
    source = ROOT / path
    try:
        with source.open(encoding='utf-8') as file:
            return json.load(file)
    except FileNotFoundError:
        # r16 原整包报告若已移走，只能从两份独立清单和原镜像核实五个分区。
        if path != R16_REPORT or source.is_symlink():
            raise
        from archived_r16 import r16_entries
        return r16_entries()


def image_pins():
    artifacts = load_json('inputs-and-images.json')['artifacts']
    pins = {}
    for partition in BASE_PARTITIONS:
        image = f'work/base/{partition}.img'
        pins[f'a33_{partition}'] = (image, artifacts[image.replace('/', '\\')])
    r16_entries = load_json(R16_REPORT)['entries']
    pins['r16_system'] = ('work/dsu/r15/system.img', r16_entries['system.img'])
    pins['r16_system_ext'] = ('work/dsu/r5/system_ext.img', r16_entries['system_ext.img'])
    pins['r16_product'] = ('work/dsu/r16/product.img', r16_entries['product.img'])
    pins['r16_vendor'] = ('work/dsu/r16/vendor.img', r16_entries['vendor.img'])
    pins['r16_odm'] = ('work/base/odm.img', r16_entries['odm.img'])

    for label, (image, pin) in pins.items():
        size, digest = pin['bytes'], pin['sha256']
        if type(size) is not int or size <= 0 or not re.fullmatch(r'[0-9a-f]{64}', digest):
            raise ValueError(f'Invalid image pin for {image}')
        yield label, image, size, digest


def verify_image(path, image, size, digest):
    with open(path, 'rb') as file:
        before = os.fstat(file.fileno())
        if not stat.S_ISREG(before.st_mode) or before.st_size != size:
            raise ValueError(f'{image}: expected a regular {size}-byte image, got {before.st_size} bytes')
        actual = hashlib.sha256()
        while block := file.read(CHUNK_SIZE):
            actual.update(block)
        after = os.fstat(file.fileno())
    if image_identity(before) != image_identity(after):
        raise ValueError(f'{image}: file changed during verification')
    if actual.hexdigest() != digest:
        raise ValueError(f'{image}: SHA-256 {actual.hexdigest()} does not match {digest}')
    print(*image_identity(before))


def image_identity(info):
    return (info.st_ino, f'{os.major(info.st_dev)}:{os.minor(info.st_dev)}',
            info.st_size, info.st_mtime_ns, info.st_ctime_ns)


def sha256_stream(stream):
    digest = hashlib.sha256()
    while block := stream.read(CHUNK_SIZE):
        digest.update(block)
    return digest.hexdigest()


def parse_manifest_dump(xmltree):
    """Read the element tree and Android attributes from an aapt2 manifest dump."""
    stack = []
    root = None
    for line in xmltree.splitlines():
        if match := XMLTREE_ELEMENT.match(line):
            indent, tag = match.groups()
            depth = len(indent)
            while stack and stack[-1][0] >= depth:
                stack.pop()
            node = ET.Element(tag)
            if stack:
                stack[-1][1].append(node)
            elif root is None:
                root = node
            else:
                raise ValueError('Multiple roots in APK manifest dump')
            stack.append((depth, node))
        elif stack and (match := (XMLTREE_ANDROID_ATTRIBUTE.fullmatch(line)
                                  or XMLTREE_SPLIT_TARGET.fullmatch(line))):
            name, value = match.groups()
            if string := XMLTREE_STRING.fullmatch(value):
                value = string[1]
            stack[-1][1].set(name, value)
    if root is None or root.tag != 'manifest':
        raise ValueError('No manifest element found in APK manifest dump')
    return root


def ims_service_declarations(xmltree):
    """Read explicit IMS service declarations from an aapt2 manifest dump."""
    root = parse_manifest_dump(xmltree)
    services = []
    for service in root.findall('application/service'):
        actions = sorted({action.get('name') for action in service.findall('intent-filter/action')
                          if action.get('name') in IMS_ACTIONS})
        if actions:
            services.append({**service.attrib, 'actions': actions, 'feature_metadata': {
                item.get('name'): item.get('value') or item.get('resource')
                for item in service.findall('meta-data')
                if item.get('name', '').startswith('android.telephony.ims.')
            }})
    return services


def camera_manifest_requirements(xmltree):
    root = parse_manifest_dump(xmltree)

    def split_types(attribute):
        return sorted({value.strip() for value in root.get(attribute, '').split(',') if value.strip()})

    return {
        'shared_user_id': root.get('sharedUserId'),
        'uses_splits': [element.get('name') for element in root.findall('uses-split')],
        'config_for_split': root.get('configForSplit'),
        'is_feature_split': root.get('isFeatureSplit'),
        'is_split_required': root.get('isSplitRequired'),
        'required_split_types': split_types('requiredSplitTypes'),
        'split_types': split_types('splitTypes'),
        'library_requirements': [
            {'tag': element.tag, **element.attrib}
            for application in root.findall('application')
            for element in application
            if element.tag in {'uses-library', 'uses-native-library', 'uses-static-library', 'uses-sdk-library'}
        ],
    }


def wallet_nfc_manifest(xmltree):
    """Read the shared UID and Java library declarations for wallet/NFC APKs."""
    root = parse_manifest_dump(xmltree)
    return {
        'shared_user_id': root.get('sharedUserId'),
        'required_uses_libraries': sorted({
            element.get('name') for element in root.findall('application/uses-library')
            if element.get('name') and element.get('required') not in ('false', '(type 0x12)0x0')
        }),
        'provided_libraries': sorted({
            element.get('name') for element in root.findall('application/library')
            if element.get('name')
        }),
    }


def adjacent_native_libs(apk):
    library_root = apk.parent / 'lib'
    if library_root.is_symlink() or not library_root.is_dir():
        return []
    libraries = []
    for abi in sorted(library_root.iterdir()):
        if abi.is_symlink() or not abi.is_dir():
            continue
        for library in sorted(abi.glob('*.so')):
            entry = {'path': library.relative_to(apk.parent).as_posix()}
            if library.is_symlink():
                entry['symlink'] = os.readlink(library)
            elif library.is_file():
                with library.open('rb') as stream:
                    entry['sha256'] = sha256_stream(stream)
            else:
                continue
            libraries.append(entry)
    return libraries


def leica_archive_entries(archive):
    return sorted({entry.filename for entry in archive.infolist()
                   if not entry.is_dir() and LEICA_APK_ENTRY.search(entry.filename)})


def probe_leica_apk(path):
    # Inspect entry names only so generic APKs need no decompression or full digest.
    if path.is_symlink() or not path.is_file():
        return []
    try:
        with ZipFile(path) as archive:
            return leica_archive_entries(archive)
    except (BadZipFile, UnicodeDecodeError):
        return []


def leica_candidates_in_directory(directory, files):
    """Find files with Leica markers and their standard base/split APK siblings."""
    apks = []
    marked = set()
    for name in files:
        path = directory / name
        if path.suffix.lower() != '.apk' or path.is_symlink() or not path.is_file():
            continue
        apks.append(name)
        if probe_leica_apk(path):
            marked.add(name)
    splits = {name for name in apks if name.startswith('split_') and name.endswith('.apk')}
    base = 'base.apk' if 'base.apk' in apks else None
    if base is None and splits:
        named_base = directory.name + '.apk'
        if set(apks) - splits == {named_base}:
            base = named_base
    if base is not None:
        package_files = {base, *splits}
        if marked & package_files:
            return marked, dict.fromkeys(package_files, base)
    return marked, {}


def apk_metadata(path, tools, *, camera=False, wallet_nfc=False):
    metadata = {'adjacent_native_libs': adjacent_native_libs(path)}
    errors = {}
    with path.open('rb') as file:
        metadata['sha256'] = sha256_stream(file)
        try:
            with ZipFile(file) as archive:
                metadata['embedded_native_libs'] = sorted({
                    name for name in archive.namelist() if APK_NATIVE_LIB.fullmatch(name)})
                if leica_entries := leica_archive_entries(archive):
                    metadata['leica_archive_entries'] = leica_entries
        except (BadZipFile, UnicodeDecodeError) as exc:
            errors['zip'] = type(exc).__name__

    for name, command in tools.items():
        arguments = ('dump', 'badging') if name == 'aapt2' else ('verify', '--print-certs')
        try:
            result = subprocess.run([command, *arguments, str(path)], check=True,
                                    stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    encoding='utf-8', errors='replace', timeout=120)
        except (OSError, subprocess.SubprocessError) as exc:
            errors[name] = (f'exit status {exc.returncode}' if isinstance(exc, subprocess.CalledProcessError)
                            else type(exc).__name__)
            continue
        if name == 'aapt2':
            package_line = re.search(r'^package: (.*)$', result.stdout, re.MULTILINE)
            fields = dict(re.findall(r"(\w+)='([^']*)'", package_line[1])) if package_line else {}
            if fields.get('name'):
                for source, key in (('name', 'package'), ('versionCode', 'version_code'),
                                    ('versionName', 'version_name'), ('split', 'split_name')):
                    if source in fields:
                        metadata[key] = fields[source]
                for key, pattern in (
                    ('requested_permissions',
                     r"^uses-permission(?:-sdk-\d+|-not-required)?:[ \t]*name='([^']+)'"),
                    ('uses_libraries', r"^uses-library:[ \t]*'([^']+)'"),
                    ('uses_optional_libraries', r"^uses-library-not-required:[ \t]*'([^']+)'"),
                ):
                    metadata[key] = sorted(set(re.findall(pattern, result.stdout, re.MULTILINE)))
            else:
                errors[name] = 'package metadata missing'
        else:
            digests = re.findall(r'^Signer #\d+ certificate SHA-256 digest: ([0-9a-fA-F]{64})$',
                                 result.stdout, re.MULTILINE)
            if digests:
                metadata['signer_cert_sha256'] = [digest.lower() for digest in digests]
            else:
                errors[name] = 'signer certificate digest missing'
    is_ims = metadata.get('package') == IMS_PACKAGE
    if (is_ims or camera or wallet_nfc) and 'aapt2' in tools:
        try:
            result = subprocess.run([tools['aapt2'], 'dump', 'xmltree', str(path),
                                     '--file', 'AndroidManifest.xml'], check=True,
                                    stdin=subprocess.DEVNULL, capture_output=True,
                                    encoding='utf-8', errors='replace', timeout=120)
            if is_ims:
                metadata['ims_service_declarations'] = ims_service_declarations(result.stdout)
            if camera:
                metadata['camera_manifest_requirements'] = camera_manifest_requirements(result.stdout)
            if wallet_nfc:
                metadata['wallet_nfc_manifest'] = wallet_nfc_manifest(result.stdout)
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            error = str(exc) if isinstance(exc, ValueError) else type(exc).__name__
            if is_ims:
                errors['ims_manifest'] = error
            if camera:
                errors['camera_manifest'] = error
            if wallet_nfc:
                errors['wallet_nfc_manifest'] = error
    if errors:
        metadata['metadata_errors'] = errors
    return metadata


def permission_allowlist_blocks(path, groups):
    with path.open('rb') as file:
        root = ET.parse(file).getroot()
    blocks = {}
    if root.tag not in {'permissions', 'config'}:
        return blocks
    for block in root:
        package = block.get('package', '')
        if block.tag not in PERMISSION_ALLOWLIST_TAGS or not package:
            continue
        if package == IMS_PACKAGE:
            group = 'qti_ims'
        elif COMPONENTS['wallet'].search(package):
            group = 'wallet'
        elif package in {'com.android.nfc', 'com.android.se'} or package.startswith(
                ('com.android.nfc.', 'com.android.se.')):
            group = 'nfc'
        else:
            continue
        if group in groups:
            block.tail = None
            blocks.setdefault(group, []).append(ET.tostring(block, encoding='unicode'))
    return blocks


def xml_local_name(element):
    return element.tag.rsplit('}', 1)[-1]


def legacy_audio_effects_tree(path):
    """Parse the line-oriented blocks used by the retained vendor .conf files."""
    stack = [[]]
    for number, line in enumerate(path.read_text(encoding='utf-8-sig').splitlines(), 1):
        line = line.partition('#')[0].strip()
        if not line:
            continue
        if match := re.fullmatch(r'([\w.-]+)\s*\{\s*(\})?', line):
            children = []
            stack[-1].append((match[1], children))
            if not match[2]:
                stack.append(children)
        elif line == '}' and len(stack) > 1:
            stack.pop()
        elif match := re.fullmatch(r'([\w.-]+)\s+([^{}]+)', line):
            stack[-1].append((match[1], match[2].strip()))
        else:
            raise ValueError(f'Unsupported effects configuration at line {number}')
    if len(stack) != 1:
        raise ValueError('Unclosed block in effects configuration')

    tree = ET.Element('audio_effects_conf')
    for name, entries in stack[0]:
        if not isinstance(entries, list):
            continue
        if name == 'libraries':
            section = ET.SubElement(tree, name)
            for library, fields in entries:
                if isinstance(fields, list):
                    for key, value in fields:
                        if key == 'path' and isinstance(value, str):
                            ET.SubElement(section, 'library', name=library, path=value)
        elif name == 'effects':
            section = ET.SubElement(tree, name)
            for effect, fields in entries:
                if not isinstance(fields, list):
                    continue
                node = ET.SubElement(section, 'effect', name=effect)
                for key, value in fields:
                    if key in {'library', 'uuid'} and isinstance(value, str):
                        node.set(key, value)
                    elif key in {'libsw', 'libhw'} and isinstance(value, list):
                        attrs = {k: v for k, v in value if k in {'library', 'uuid'} and isinstance(v, str)}
                        ET.SubElement(node, key, attrs)
        elif name in {'output_session_processing', 'pre_processing'}:
            section = ET.SubElement(tree, 'postprocess' if name == 'output_session_processing' else 'preprocess')
            for stream, uses in entries:
                if isinstance(uses, list):
                    route = ET.SubElement(section, 'stream', type=stream)
                    for effect, parameters in uses:
                        if isinstance(parameters, list):
                            ET.SubElement(route, 'apply', effect=effect)
    return tree


def expand_audio_includes(tree, path):
    """Expand local XML fragments and report includes outside the supported layout."""
    root_dir = path.parent.resolve()
    include_tag = '{http://www.w3.org/2001/XInclude}include'
    issues = []
    fragments = {}
    expanded = 0

    def expand(parent, current, ancestors):
        nonlocal expanded
        for index in reversed(range(len(parent))):
            child = parent[index]
            if child.tag != include_tag:
                expand(child, current, ancestors)
                continue
            href = child.get('href', '')
            parts = href.split('/')
            if (not href or any(part in ('', '.', '..') for part in parts)
                    or any(char in href for char in '\\:#?\x00')
                    or child.get('parse', 'xml') != 'xml' or 'xpointer' in child.attrib):
                issues.append({'href': href, 'status': 'unsupported_include'})
                continue
            target = current.parent.joinpath(*parts)
            try:
                is_local_file = (target.is_relative_to(root_dir)
                                 and target.resolve(strict=True) == target and target.is_file())
            except (OSError, RuntimeError):
                issues.append({'href': href, 'status': 'unreadable_include'})
                continue
            if not is_local_file:
                issues.append({'href': href, 'status': 'unsupported_include'})
                continue
            if target in ancestors or len(ancestors) >= 16:
                issues.append({'href': href, 'status': 'include_cycle_or_depth_limit'})
                continue
            if expanded >= 128:
                issues.append({'href': href, 'status': 'include_count_limit'})
                continue
            try:
                content = target.read_bytes()
            except OSError:
                issues.append({'href': href, 'status': 'unreadable_include'})
                continue
            fragments[target.relative_to(root_dir).as_posix()] = hashlib.sha256(content).hexdigest()
            expanded += 1
            try:
                fragment = ET.fromstring(content)
            except (ET.ParseError, LookupError, ValueError):
                issues.append({'href': href, 'status': 'invalid_include_xml'})
                continue
            expand(fragment, target, {*ancestors, target})
            parent[index] = fragment

    expand(tree, root_dir / path.name, {root_dir / path.name})
    return issues, fragments


def dolby_effect_config(path):
    """Read declared Dolby registrations from a vendor XML or legacy CONF file."""
    if path.suffix.lower() == '.conf':
        tree = legacy_audio_effects_tree(path)
    else:
        tree = ET.parse(path).getroot()
        if xml_local_name(tree) != 'audio_effects_conf':
            return None
    include_tag = '{http://www.w3.org/2001/XInclude}include'
    has_xinclude = any(element.tag == include_tag for element in tree.iter())
    include_issues, include_sha256 = expand_audio_includes(tree, path) if has_xinclude else ([], {})
    libraries = {}
    effects = []
    routes = {}
    for section in tree:
        if xml_local_name(section) == 'libraries':
            for library in section:
                key, location = library.get('name'), library.get('path')
                if xml_local_name(library) == 'library' and key and location:
                    libraries.setdefault(key, set()).add(location)
        elif xml_local_name(section) == 'effects':
            effects.extend(effect for effect in section if xml_local_name(effect) in {'effect', 'effectProxy'})
        elif xml_local_name(section) in {'preprocess', 'postprocess', 'deviceEffects'}:
            for route in section:
                for apply in route:
                    if xml_local_name(apply) == 'apply' and apply.get('effect'):
                        routes.setdefault(apply.get('effect'), []).append({
                            'section': xml_local_name(section),
                            'tag': xml_local_name(route),
                            'attributes': dict(route.attrib),
                        })
    registrations = []
    by_uuid = {}
    for effect in effects:
        effect_name = effect.get('name', '')
        library = effect.get('library', '')
        uuid = effect.get('uuid', '').lower()
        registered_paths = sorted(libraries.get(library, ()))
        proxy_libraries = []
        for child in effect:
            role = xml_local_name(child)
            if role in {'libsw', 'libhw'} and child.get('library'):
                backend = child.get('library')
                proxy_libraries.append({'role': role, 'library': backend,
                                        'uuid': child.get('uuid', '').lower(),
                                        'declared_paths': sorted(libraries.get(backend, ()))})
        library_names = {library, *(item['library'] for item in proxy_libraries)}
        library_paths = [*registered_paths, *(path for item in proxy_libraries for path in item['declared_paths'])]
        is_dolby = (bool(library_names & {'dap', 'dap_mod', 'gamedap', 'vqe'})
                    or 'dolby' in effect_name.lower()
                    or any(COMPONENTS['dolby'].search(Path(item).name) for item in library_paths))
        if not is_dolby:
            continue
        registration = {'effect': effect_name, 'uuid': uuid, 'library': library,
                        'declared_paths': registered_paths, 'configured_routes': routes.get(effect_name, [])}
        if proxy_libraries:
            registration['proxy_libraries'] = proxy_libraries
        registrations.append(registration)
        if uuid:
            by_uuid.setdefault(uuid, []).append(effect_name)
    return {'registrations': registrations,
            'shared_uuids': {uuid: names for uuid, names in sorted(by_uuid.items()) if len(names) > 1},
            'has_xinclude': has_xinclude, 'include_issues': include_issues,
            'include_sha256': include_sha256}


def dolby_library_abi(path, relative_path):
    """Check the ELF type and ABI for a candidate in a lib or lib64 directory."""
    if path.is_symlink():
        return 'symlink_unresolved'
    if not path.is_file():
        return 'not_regular'
    with path.open('rb') as binary:
        header = binary.read(64)
    if len(header) < 52 or header[:4] != b'\x7fELF' or header[5:7] != b'\x01\x01':
        return 'invalid_elf_header'
    elf_class = header[4]
    if elf_class == 2 and len(header) < 64:
        return 'invalid_elf_header'
    elf_type = int.from_bytes(header[16:18], 'little')
    machine = int.from_bytes(header[18:20], 'little')
    # Android ARM and AArch64 use ELFCLASS32/EM_ARM and ELFCLASS64/EM_AARCH64.
    abi = {(1, 40): 'arm', (2, 183): 'arm64'}.get((elf_class, machine))
    if elf_type != 3 or abi is None:
        return 'unexpected_elf_type_or_abi'
    library_dirs = set(Path(relative_path).parts[:-1]) & {'lib', 'lib64'}
    if (library_dirs == {'lib'} and abi != 'arm') or (library_dirs == {'lib64'} and abi != 'arm64'):
        return 'abi_directory_mismatch'
    return abi


def correlate_dolby_effects(entries, libraries, mount, partitions):
    abi_by_path = {}
    exact_by_path = {}
    for entry in entries:
        for registration in entry.get('audio_effect_config', {}).get('registrations', []):
            for implementation in (registration, *registration.get('proxy_libraries', ())):
                matches = set()
                for location in implementation['declared_paths']:
                    matches.update(libraries.get(Path(location).name, ()))
                implementation['same_image_filename_matches'] = sorted(matches)
                for path in sorted(matches - abi_by_path.keys()):
                    abi_by_path[path] = dolby_library_abi(mount / path.lstrip('/'), path)
                implementation['same_image_library_abi'] = {path: abi_by_path[path] for path in sorted(matches)}
                for location in implementation['declared_paths']:
                    if location.startswith('/') and location not in exact_by_path:
                        status, path = inspect_partition_file(location, partitions)
                        result = {'file_status': status}
                        if status == 'regular_file':
                            try:
                                result['abi'] = dolby_library_abi(path, location)
                                with path.open('rb') as binary:
                                    result['sha256'] = sha256_stream(binary)
                            except OSError:
                                result = {'file_status': 'unreadable'}
                        exact_by_path[location] = result
                implementation['absolute_library_paths'] = {
                    location: exact_by_path[location]
                    for location in implementation['declared_paths'] if location.startswith('/')
                }


def agp_references(path):
    """Look for the known config filenames in likely display consumers."""
    references = set()
    overlap = b''
    with path.open('rb') as file:
        if file.read(4) != b'\x7fELF':
            return []
        while block := file.read(CHUNK_SIZE):
            window = overlap + block
            references.update(name for name in AGP_CONFIGS if name in window)
            if len(references) == len(AGP_CONFIGS):
                break
            overlap = window[-max(map(len, AGP_CONFIGS)):]
    return sorted(name.decode('ascii') for name in references)


def walk_error(error):
    raise error


def find_candidates(mount, label, tools, *, partitions=None):
    if partitions is None:
        partitions = {label.split('_', 1)[1]: mount}
    if label == 'r16_system':
        groups = ('agp', 'qti_ims', 'dolby', 'wallet', 'nfc')
    elif label in {'r16_system_ext', 'r16_product'}:
        groups = ('qti_ims', 'dolby', 'wallet', 'nfc')
    else:
        groups = (*COMPONENTS, 'trusted_apps')
    candidates = {group: [] for group in groups}
    library_paths = {}
    for directory, subdirs, files in os.walk(mount, followlinks=False, onerror=walk_error):
        subdirs.sort()
        directory = Path(directory)
        relative_dir = directory.relative_to(mount)
        leica_files, leica_group = set(), {}
        if label in LEICA_APK_SCAN_IMAGES:
            leica_files, leica_group = leica_candidates_in_directory(directory, files)
        # SystemConfig also scans SKU subdirectories on vendor and ODM.
        permission_dir = relative_dir in PERMISSION_XML_DIRS or (
            label in {'a33_vendor', 'a33_odm', 'r16_vendor', 'r16_odm'}
            and relative_dir.name.startswith('sku_')
            and relative_dir.parent in PERMISSION_XML_DIRS)
        for name in sorted(files):
            path = directory / name
            relative = relative_dir / name
            suffix = path.suffix.lower()
            if 'dolby' in groups and suffix == '.so':
                library_paths.setdefault(name, []).append('/' + relative.as_posix())
            permission_xml = permission_dir and suffix == '.xml'
            references = []
            # APKs can have generic split filenames inside a named package directory.
            subject = relative.as_posix() if suffix == '.apk' else name
            matches = [group for group, pattern in COMPONENTS.items()
                       if group in groups and pattern.search(subject)]
            if 'camera' not in matches and (name in leica_group or name in leica_files):
                matches.append('camera')
            if 'agp' in groups:
                agp_named = bool(AGP_NAME.search(name))
                config_dir = any(part.lower() == 'agp' for part in relative.parts[:-1])
                if (agp_named or DISPLAY_BINARY.fullmatch(name)) and not path.is_symlink() and path.is_file():
                    references = agp_references(path)
                if agp_named or config_dir or references:
                    matches.append('agp')
            if 'trusted_apps' in groups:
                ta_dir = any(part.lower() in {'ta', 'tee', 'trustzone', 'tzapps'}
                             for part in relative.parts[:-1])
                firmware = suffix in FIRMWARE_SUFFIXES or FIRMWARE_SPLIT.fullmatch(suffix)
                if suffix in TA_SUFFIXES or (firmware and (ta_dir or 'wallet' in matches)):
                    matches.append('trusted_apps')
            if not matches and not permission_xml:
                continue

            entry = {'path': '/' + relative.as_posix()}
            allowlists = {}
            info = path.lstat()
            if stat.S_ISLNK(info.st_mode):
                entry['symlink'] = os.readlink(path)
            elif stat.S_ISREG(info.st_mode):
                entry['bytes'] = info.st_size
                if references:
                    entry['agp_config_references'] = references
                if suffix == '.apk':
                    entry.update(apk_metadata(path, tools, camera='camera' in matches,
                                              wallet_nfc='wallet' in matches or 'nfc' in matches))
                    if name in leica_group:
                        entry['leica_candidate_base_apk'] = '/' + (relative_dir / leica_group[name]).as_posix()
                elif label in {'a33_vendor', 'r16_vendor'} and 'dolby' in matches:
                    with path.open('rb') as stream:
                        entry['sha256'] = sha256_stream(stream)
                if ('dolby' in matches and suffix in {'.xml', '.conf'}
                        and name.lower().startswith(('audio_effects', 'audio-effects'))):
                    try:
                        config = dolby_effect_config(path)
                    except (ET.ParseError, LookupError, ValueError) as exc:
                        entry['audio_effect_config_error'] = str(exc)
                    else:
                        if config is not None:
                            entry['audio_effect_config'] = config
                if permission_xml:
                    try:
                        allowlists = permission_allowlist_blocks(path, groups)
                    except (ET.ParseError, LookupError, ValueError) as exc:
                        print(f"inspect_dsu_inputs: {label}{entry['path']}: {exc}", file=sys.stderr)
                    matches.extend(group for group in allowlists if group not in matches)
            else:
                continue
            for group in matches:
                if group in allowlists:
                    candidates[group].append({**entry, 'permission_allowlist_blocks': allowlists[group]})
                else:
                    candidates[group].append(entry)
    if 'dolby' in candidates:
        correlate_dolby_effects(candidates['dolby'], library_paths, mount, partitions)
    return candidates


def compare_vendor_dolby(base_entries, port_entries):
    def by_path(entries):
        comparison = {}
        for entry in entries:
            config = entry.get('audio_effect_config', {})
            libraries = {}
            for registration in config.get('registrations', ()):
                for implementation in (registration, *registration.get('proxy_libraries', ())):
                    libraries.update(implementation.get('absolute_library_paths', {}))
            comparison[entry['path']] = (
                entry.get('sha256'), entry.get('symlink'), config.get('include_sha256', {}),
                config.get('include_issues', []), libraries,
            )
        return comparison

    base, port = by_path(base_entries), by_path(port_entries)
    common = base.keys() & port.keys()
    changed = sorted(path for path in common if base[path] != port[path])
    return {'added': sorted(port.keys() - base.keys()),
            'removed': sorted(base.keys() - port.keys()),
            'changed': changed,
            'unchanged_count': len(common) - len(changed)}


def camera_split_requirements(members):
    splits = {entry['split_name']: entry.get('camera_manifest_requirements')
              for entry in members if entry.get('split_name')}
    feature_flags = ('true', '(type 0x12)0xffffffff', '(type 0x12)0x1')
    feature_splits = {name for name, manifest in splits.items()
                      if manifest and manifest.get('is_feature_split') in feature_flags}
    problems = set()
    provided_types = set()
    required_types = set()
    feature_dependencies = {}
    for entry in members:
        requirements = entry.get('camera_manifest_requirements')
        if requirements is None:
            problems.add('missing_camera_manifest_requirements')
            continue
        name = entry.get('split_name')
        dependencies = requirements['uses_splits']
        if any(not split or split == name or split not in splits for split in dependencies):
            problems.add('missing_or_invalid_required_split')
        if name in feature_splits:
            feature_dependencies[name] = [split for split in dependencies if split in feature_splits]
        elif name and (target := requirements['config_for_split']) is not None:
            if target not in splits or target == name:
                problems.add('missing_or_invalid_required_split')
            elif target not in feature_splits:
                problems.add('config_targets_non_feature_split')
        required = requirements['is_split_required']
        if not splits and required not in (None, 'false', '(type 0x12)0x0'):
            problems.add('split_required_but_no_split_found')
        provided_types.update(requirements['split_types'])
        required_types.update(requirements['required_split_types'])
    # Remove features whose dependencies have already been resolved. A cycle stalls the pass.
    remaining = {name: set(deps) for name, deps in feature_dependencies.items()}
    while remaining:
        resolved = {name for name, deps in remaining.items() if not deps}
        if not resolved:
            problems.add('cyclic_feature_split_dependencies')
            break
        remaining = {name: deps - resolved for name, deps in remaining.items() if name not in resolved}
    if required_types - provided_types:
        problems.add('missing_required_split_types')
    return sorted(problems)


def summarize_leica_candidates(images):
    """Rank marker-bearing sets per package using metadata from the pinned A3.3 images."""
    groups = {}
    for label in sorted(LEICA_APK_SCAN_IMAGES & images.keys()):
        for entry in images[label]['components'].get('camera', ()):
            if not entry['path'].lower().endswith('.apk') or 'symlink' in entry:
                continue
            base_path = entry.get('leica_candidate_base_apk', entry['path'])
            groups.setdefault((label, base_path), []).append(entry)

    candidates = []
    for (label, base_path), members in sorted(groups.items()):
        if not any(entry.get('leica_archive_entries') for entry in members):
            continue
        bases = [entry for entry in members if entry['path'] == base_path]
        base = bases[0] if len(bases) == 1 else {}
        package = base.get('package')
        version_code = base.get('version_code', '')
        certificates = set(base.get('signer_cert_sha256', ()))
        split_apks = [entry for entry in members if entry['path'] != base_path]
        splits = [entry.get('split_name') for entry in split_apks]
        problems = []
        if len(bases) != 1:
            problems.append('missing_or_duplicate_base_apk')
        if not package or not re.fullmatch(r'[0-9]{1,20}', version_code):
            problems.append('missing_base_metadata')
        if not certificates:
            problems.append('missing_base_certificate')
        if any('zip' in entry.get('metadata_errors', {}) for entry in members):
            problems.append('invalid_apk_archive')
        if (base.get('split_name') or any(not split for split in splits)
                or len(splits) != len(set(splits))):
            problems.append('invalid_or_duplicate_split_names')
        if any(entry.get('package') != package or entry.get('version_code') != version_code
               for entry in members):
            problems.append('package_or_version_mismatch')
        if any(not entry.get('signer_cert_sha256') for entry in split_apks):
            problems.append('missing_split_certificate')
        if certificates and any(entry.get('signer_cert_sha256')
                                and set(entry['signer_cert_sha256']) != certificates for entry in members):
            problems.append('certificate_mismatch')
        candidates.append({'image': label, 'base_apk': base_path, 'package': package,
                           'version_code': version_code, 'version_name': base.get('version_name'),
                           'apk_paths': sorted(entry['path'] for entry in members),
                           'observed_packages': sorted({entry['package'] for entry in members
                                                        if entry.get('package')}),
                           'metadata_issues': problems})

    ranked = {}
    for row in candidates:
        if row['metadata_issues']:
            continue
        package, version = row['package'], int(row['version_code'])
        if package not in ranked or version > ranked[package][0]:
            ranked[package] = (version, [])
        if version == ranked[package][0]:
            ranked[package][1].append({'image': row['image'], 'base_apk': row['base_apk']})
    return {'candidates': candidates, 'highest_version_code_by_package': {
        package: {'version_code': str(version), 'candidates': matches}
        for package, (version, matches) in sorted(ranked.items())
    }}


def inspect_partition_file(file, partitions):
    """Map an Android path to a scanned partition and inspect it without following links."""
    parts = file.split('/')
    if (len(parts) < 3 or parts[0]
            or any(part in ('', '.', '..') or ':' in part or '\\' in part or '\x00' in part
                   for part in parts[1:])):
        return 'unsupported_path', None
    partition = parts[1]
    # Recognize the Android /system/vendor alias only when the system image declares it.
    if partition == 'system' and parts[2] == 'vendor' and 'system' in partitions:
        alias = partitions['system'] / 'system/vendor'
        try:
            if alias.parent.is_symlink():
                return 'symlink_unresolved', None
            if alias.is_symlink() and os.readlink(alias) in {'/vendor', '../vendor'}:
                parts = parts[1:]
                partition = 'vendor'
        except OSError:
            return 'unreadable', None
    if partition not in partitions:
        return 'partition_not_scanned', None
    # The retained system image is system-as-root. The other images mount at their partition paths.
    relative = parts[1:] if partition == 'system' else parts[2:]
    if not relative:
        return 'not_regular', None
    path = partitions[partition]
    for component in relative:
        path = path / component
        try:
            info = path.lstat()
        except (FileNotFoundError, NotADirectoryError):
            return 'missing', None
        except OSError:
            return 'unreadable', None
        if stat.S_ISLNK(info.st_mode):
            return 'symlink_unresolved', None
    if not stat.S_ISREG(info.st_mode):
        return 'not_regular', None
    return 'regular_file', path


def r16_library_file_status(file, mounts):
    partitions = {label.removeprefix('r16_'): mount for label, mount in mounts.items()}
    status, _ = inspect_partition_file(file, partitions)
    return status


def leica_library_preflight(images, mount_root, summary):
    """Look for donor Java shared-library declarations and their files in r16 images."""
    required_by_apk = {}
    for group in summary['candidates']:
        paths = set(group['apk_paths'])
        label = group['image']
        for entry in images[label]['components']['camera']:
            if entry['path'] in paths and 'uses_libraries' in entry:
                required_by_apk[(label, entry['path'])] = set(entry['uses_libraries'])
    needed = set().union(*required_by_apk.values())
    declarations = {}
    errors = []
    partitions = sorted(label for label in images if label.startswith('r16_')) if needed else []
    mounts = {label: (mount_root / label).resolve(strict=True) for label in partitions}
    for label, mount in mounts.items():
        for relative_dir in sorted(PERMISSION_XML_DIRS):
            directory = mount / relative_dir
            if not directory.is_dir() or directory.resolve() != directory:
                continue
            for path in sorted(directory.glob('*.xml')):
                if path.is_symlink() or not path.is_file():
                    continue
                relative = '/' + path.relative_to(mount).as_posix()
                try:
                    root = ET.parse(path).getroot()
                except (ET.ParseError, OSError, LookupError, ValueError) as exc:
                    errors.append({'image': label, 'path': relative, 'error': str(exc)})
                    continue
                if root.tag not in {'permissions', 'config'}:
                    continue
                for library in root.findall('library'):
                    name, file = library.get('name'), library.get('file')
                    if name and file:
                        dependencies = sorted({dep.strip() for dep in library.get('dependency', '').split(':')
                                               if dep.strip()})
                        declarations.setdefault(name, []).append({
                            'image': label, 'path': relative, 'file': file, 'dependencies': dependencies,
                        })

    apks = []
    for (label, path), names in sorted(required_by_apk.items()):
        reachable = set(names)
        pending = list(names)
        while pending:
            name = pending.pop()
            for provider in declarations.get(name, ()):
                for dependency in provider['dependencies']:
                    if dependency not in reachable:
                        reachable.add(dependency)
                        pending.append(dependency)
        declared = {
            name: [{**provider, 'file_status': r16_library_file_status(provider['file'], mounts)}
                   for provider in declarations[name]]
            for name in sorted(reachable & declarations.keys())
        }
        apks.append({
            'image': label, 'path': path, 'required_java_libraries': sorted(names),
            'declared': declared,
            'without_partition_xml_declaration': sorted(reachable - declarations.keys()),
        })
    return {'searched_images': partitions if needed else [], 'xml_errors': errors, 'apks': apks}


def leica_source_file(mount, path):
    parts = path.split('/')
    if parts[0] or any(not part or part in ('.', '..') or ':' in part or '\\' in part or '\x00' in part
                       for part in parts[1:]):
        raise ValueError(f'Invalid image path: {path!r}')
    source = mount.joinpath(*parts[1:])
    if source.resolve(strict=True) != source or not source.is_file():
        raise ValueError(f'Expected a regular file without symbolic links: {path}')
    return source


def package_leica_candidate(images, mount_root, package, output):
    """Write one verified donor set and its source manifest to an offline ZIP stream."""
    summary = summarize_leica_candidates(images)
    latest = summary['highest_version_code_by_package'].get(package)
    if latest is None:
        raise ValueError(f'No metadata-consistent Leica candidate for {package}')
    for candidate in summary['candidates']:
        version_code = candidate['version_code']
        if (package in candidate['observed_packages'] and candidate['metadata_issues']
                and (not re.fullmatch(r'[0-9]{1,20}', version_code)
                     or int(version_code) >= int(latest['version_code']))):
            raise ValueError(f'Unresolved Leica candidate at {candidate["base_apk"]} for {package}')
    if len(latest['candidates']) != 1:
        raise ValueError(f'Multiple Leica candidates share the highest version for {package}. Inspect the JSON report.')
    selection, = latest['candidates']
    label = selection['image']
    base_path = selection['base_apk']
    row = next(candidate for candidate in summary['candidates']
               if candidate['image'] == label and candidate['base_apk'] == base_path)
    image = images[label]
    entries = {entry['path']: entry for entry in image['components']['camera']}
    members = [entries[path] for path in row['apk_paths']]
    problems = camera_split_requirements(members)
    if problems:
        raise ValueError(f'Unresolved manifest requirements for {package}: {", ".join(problems)}')
    files = {}
    links = {}
    for apk_path in row['apk_paths']:
        apk = entries[apk_path]
        files[apk_path] = apk['sha256']
        for library in apk.get('adjacent_native_libs', ()):
            path = apk_path.rsplit('/', 1)[0] + '/' + library['path']
            if 'symlink' in library:
                links[path] = library['symlink']
            else:
                files[path] = library['sha256']

    mount = (mount_root / label).resolve(strict=True)
    # Preserve the package as a unit. Unclassified siblings need manifest review first.
    apk_directory = leica_source_file(mount, base_path).parent
    selected_apks = {leica_source_file(mount, path) for path in row['apk_paths']}
    if apk_directory != mount and apk_directory.name not in {'app', 'priv-app', 'data-app'}:
        unresolved = sorted(path.name for path in apk_directory.iterdir()
                            if path.suffix.lower() == '.apk' and path not in selected_apks)
        if unresolved:
            raise ValueError(f'Unclassified APK siblings for {package}: {", ".join(unresolved)}')
    library_dir = apk_directory / 'lib'
    if library_dir.is_symlink():
        raise ValueError(f'Symbolic library directory for {package}')
    if library_dir.is_dir() and any(path.is_symlink() for path in library_dir.iterdir()):
        raise ValueError(f'Symbolic ABI directory for {package}')
    with ZipFile(output, 'w') as archive:
        for path, digest in sorted(files.items()):
            source = leica_source_file(mount, path)
            hasher = hashlib.sha256()
            with source.open('rb') as stream, archive.open('payload' + path, 'w', force_zip64=True) as payload:
                while chunk := stream.read(CHUNK_SIZE):
                    hasher.update(chunk)
                    payload.write(chunk)
            if hasher.hexdigest() != digest:
                raise ValueError(f'Donor file changed since inspection: {path}')
        manifest = {'candidate': row, 'source_image': {key: image[key] for key in ('image', 'bytes', 'sha256')},
                    'signer_cert_sha256': entries[base_path]['signer_cert_sha256'],
                    'apk_requirements': {
                        entry['path']: {key: entry[key] for key in (
                            'camera_manifest_requirements', 'requested_permissions', 'uses_libraries',
                            'uses_optional_libraries', 'embedded_native_libs',
                        ) if key in entry} for entry in members
                    },
                    'payload_sha256': files, 'adjacent_library_links': links}
        archive.writestr('leica-source.json', json.dumps(manifest, indent=2) + '\n')


def ims_package_locations(entries):
    return [{'image': entry['image'], 'path': entry['path']} for entry in entries]


def compare_ims_packages(images):
    """Compare unambiguous IMS APK pairs by their declared split names."""
    sides = {'a33': {}, 'r16': {}}
    for label, image in images.items():
        side = sides.get(label.split('_', 1)[0])
        if side is None:
            continue
        for entry in image['components'].get('qti_ims', []):
            if entry.get('package') != IMS_PACKAGE:
                continue
            split = entry.get('split_name') or ''
            side.setdefault(split, []).append({'image': label, **entry})

    fields = ('sha256', 'version_code', 'version_name', 'signer_cert_sha256',
              'requested_permissions',
              'uses_libraries', 'uses_optional_libraries', 'embedded_native_libs',
              'adjacent_native_libs', 'ims_service_declarations')
    comparison = []
    for split in sorted(sides['a33'].keys() | sides['r16'].keys()):
        base = sides['a33'].get(split, [])
        port = sides['r16'].get(split, [])
        row = {'split_name': split, 'a33': ims_package_locations(base), 'r16': ims_package_locations(port)}
        if len(base) == len(port) == 1:
            available = [field for field in fields if field in base[0] and field in port[0]]
            row['changed_fields'] = [field for field in available if base[0][field] != port[0][field]]
            row['unavailable_fields'] = [field for field in fields if field not in available]
        comparison.append(row)
    return comparison


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest='command', required=True)
    verification = commands.add_parser('verify-image')
    verification.add_argument('path')
    verification.add_argument('image')
    verification.add_argument('size', type=int)
    verification.add_argument('digest')
    identity = commands.add_parser('image-stat')
    identity.add_argument('path')
    pins = commands.add_parser('pins')
    scan = commands.add_parser('scan')
    scan.add_argument('mount_root', type=Path)
    scan.add_argument('--verified-pins', required=True)
    for command in (pins, scan):
        command.add_argument('--aapt2', metavar='PATH')
        command.add_argument('--apksigner', metavar='PATH')
        command.add_argument('--stage-leica', metavar='PACKAGE', help='Write a Leica donor ZIP to stdout')
    args = parser.parse_args()

    if args.command == 'verify-image':
        verify_image(args.path, args.image, args.size, args.digest)
        return
    if args.command == 'image-stat':
        print(*image_identity(os.stat(args.path)))
        return
    tools = {}
    for name in ('aapt2', 'apksigner'):
        if tool := getattr(args, name):
            if not (executable := shutil.which(tool)):
                parser.error(f'{name} executable unavailable: {tool}')
            with open(executable, 'rb') as binary:
                if Path(executable).suffix.lower() in {'.exe', '.bat', '.cmd'} or binary.read(2) == b'MZ':
                    parser.error(f'{name} requires a Linux Android SDK tool executable in WSL')
            tools[name] = os.path.abspath(executable)
    if args.stage_leica and tools.keys() != {'aapt2', 'apksigner'}:
        parser.error('--stage-leica requires both --aapt2 and --apksigner')
    if args.command == 'pins':
        for pin in image_pins():
            if not args.stage_leica or pin[0] in LEICA_APK_SCAN_IMAGES:
                print(*pin, sep='\t')
        return

    expected_pins = [pin for pin in image_pins() if not args.stage_leica or pin[0] in LEICA_APK_SCAN_IMAGES]
    if args.verified_pins.splitlines() != ['\t'.join(map(str, pin)) for pin in expected_pins]:
        raise ValueError('Image pins differ from the project inventory')
    mounted = {}
    for label, _, _, _ in expected_pins:
        mount = args.mount_root / label
        if not mount.is_mount():
            raise ValueError(f'Image mount missing: {label}')
        release, partition = label.split('_', 1)
        mounted.setdefault(release, {})[partition] = mount

    report = {}
    for label, image, size, digest in expected_pins:
        release, partition = label.split('_', 1)
        partitions = mounted[release]
        report[label] = {'image': image, 'bytes': size, 'sha256': digest,
                         'components': find_candidates(partitions[partition], label, tools,
                                                       partitions=partitions)}
    if args.stage_leica:
        package_leica_candidate(report, args.mount_root, args.stage_leica, sys.stdout.buffer)
        return
    skipped = {'A3.3': ['vendor_dlkm'], 'r16': []}
    results = {'images': report, 'skipped_partitions': skipped}
    if report.keys() >= {'a33_vendor', 'r16_vendor'}:
        results['dolby_vendor_comparison'] = compare_vendor_dolby(
            report['a33_vendor']['components']['dolby'],
            report['r16_vendor']['components']['dolby'],
        )
    results['leica_candidate_summary'] = summarize_leica_candidates(report)
    if 'aapt2' in tools:
        results['leica_library_preflight'] = leica_library_preflight(
            report, args.mount_root, results['leica_candidate_summary'],
        )
        results['ims_package_comparison'] = compare_ims_packages(report)
    json.dump(results, sys.stdout, separators=(',', ':'))
    print()


if __name__ == '__main__':
    try:
        main()
    except (OSError, ValueError, KeyError, TypeError) as error:
        sys.exit(f'inspect_dsu_inputs: {error}')
