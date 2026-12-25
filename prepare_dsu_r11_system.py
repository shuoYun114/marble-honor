"""Migrate legacy Honor task placements to the cgroups used on marble."""
from io import BytesIO
import json
from pathlib import Path
import re
import tarfile

from prepare_dsu_r7_product import ROOT

WORK = ROOT / 'work/dsu/r11'
IO_REFERENCE = ROOT / 'work/dsu/scheduling-reference/lunaris-vendor/etc/task_profiles.json'
SOURCE = ROOT / 'work/dsu/r4/system.tar'
PROFILE_PATH = 'system/etc/task_profiles.json'
INIT_DIR = 'system/etc/init/'
FILES = {INIT_DIR + name for name in (
    'audioserver.rc', 'distributed_file.rc', 'hilogcat.rc', 'hwioch.rc',
    'shutanim.rc', 'update_engine.rc',
)}
SCHEDULE = {
    '/dev/stune/foreground/tasks': ('HighPerformance', 'foreground'),
    '/dev/stune/system-background/tasks': ('ServicePerformance', 'system-background'),
    '/dev/stune/top-app/tasks': ('MaxPerformance', 'top-app'),
}
LEGACY_BACKGROUND_CPU = '/dev/cpuctl/bg_non_interactive/tasks'
FREEZER_VALUES = {'FreezerFrozen': ('FROZEN', '1'), 'FreezerThawed': ('THAWED', '0')}


def migrate_profiles(content):
    data = json.loads(content)
    verify_profiles(content)
    attributes = {attr['Name']: attr for attr in data['Attributes']}
    freezer = attributes['FreezerState']
    if (freezer['Controller'], freezer['File']) != ('freezer', 'cgroup.freeze'):
        raise ValueError('FreezerState does not address cgroup v2')
    profiles = {profile['Name']: profile for profile in data['Profiles']}
    if 'HighIoPriority' in profiles or any(
            entry['Name'] == 'HighIoPriority' for entry in data.get('AggregateProfiles', ())):
        raise ValueError('HighIoPriority is already defined')
    io_profile, = (row for row in json.loads(IO_REFERENCE.read_bytes())['Profiles']
                   if row['Name'] == 'HighIoPriority')
    expected = [{'Name': 'JoinCgroup', 'Params': {'Controller': 'blkio', 'Path': ''}}]
    if io_profile['Actions'] != expected:
        raise ValueError('Lunaris HighIoPriority differs from the inspected profile')
    for name, (legacy, replacement) in FREEZER_VALUES.items():
        source = {'Name': 'SetAttribute', 'Params': {'Name': 'FreezerState', 'Value': legacy}}
        if profiles[name]['Actions'] != [source]:
            raise ValueError(f'Unexpected {name} profile')
        profiles[name]['Actions'][0]['Params']['Value'] = replacement
    data['Profiles'].append(io_profile)
    return (json.dumps(data, indent=2) + '\n').encode()


def migrate_services(content):
    """Preserve service headers and unrelated CPuset/IO placements."""
    lines = content.splitlines(keepends=True)
    result = []
    changes = []
    first = 0
    while first < len(lines):
        last = first + 1
        while last < len(lines) and not re.match(r'^(?:service|on|import)\s', lines[last]):
            last += 1
        section = lines[first:last]
        if section[0].startswith('service '):
            section, change = migrate_service(section)
            if change:
                changes.append(change)
        result.extend(section)
        first = last
    return ''.join(result), changes


def migrate_service(section):
    writes = [i for i, line in enumerate(section) if line.lstrip().startswith('writepid ')]
    profiles = [i for i, line in enumerate(section) if line.lstrip().startswith('task_profiles ')]
    obsolete = {token for i in writes for token in section[i].split()[1:] if token.startswith('/dev/stune/')}
    if not obsolete:
        return section, None
    if len(obsolete) != 1 or not obsolete.issubset(SCHEDULE) or len(profiles) > 1:
        raise ValueError(f'Unexpected legacy CPU placement in {section[0].strip()}')
    legacy_path = obsolete.pop()
    profile, target = SCHEDULE[legacy_path]
    updated = list(section)
    for i in writes:
        line = section[i]
        tokens = line.split()[1:]
        if legacy_path not in tokens:
            continue
        tokens.remove(legacy_path)
        if target == 'system-background' and LEGACY_BACKGROUND_CPU in tokens:
            tokens.remove(LEGACY_BACKGROUND_CPU)
        updated[i] = f'    writepid {" ".join(tokens)}\n' if tokens else ''
    if profiles:
        index = profiles[0]
        if profile not in section[index].split()[1:]:
            updated[index] = section[index].rstrip() + f' {profile}\n'
    else:
        updated[writes[0]] += f'    task_profiles {profile}\n'
    return updated, {'service': section[0].split()[1], 'old_path': legacy_path, 'profile': profile}


def verify_profiles(content):
    profiles = {p['Name']: p['Actions'] for p in json.loads(content)['Profiles']}
    for name, path in SCHEDULE.values():
        required = {'Name': 'JoinCgroup', 'Params': {'Controller': 'cpu', 'Path': path}}
        if profiles.get(name) != [required]:
            raise ValueError(f'Unexpected task profile semantics for {name}')


def main():
    WORK.mkdir(exist_ok=True)
    temporary = WORK / 'system.tar.partial'
    updated = {}
    checked_profiles = False
    chunk_bytes = 4 << 20
    with tarfile.open(SOURCE, 'r|', bufsize=chunk_bytes) as before:
        with tarfile.open(temporary, 'w|', bufsize=chunk_bytes, copybufsize=chunk_bytes,
                          format=tarfile.PAX_FORMAT) as after:
            for member in before:
                path = member.name.removeprefix('./')
                data = before.extractfile(member) if member.isfile() else None
                if path in FILES | {PROFILE_PATH}:
                    if data is None:
                        raise ValueError(f'Expected a regular file: {path}')
                    source = data.read()
                    if path == PROFILE_PATH:
                        if checked_profiles:
                            raise ValueError('Duplicate task-profile table')
                        encoded = migrate_profiles(source)
                        member.size = len(encoded)
                        member.pax_headers.pop('size', None)
                        data = BytesIO(encoded)
                        checked_profiles = True
                    else:
                        migrated, changes = migrate_services(source.decode())
                        if path in updated or not changes or '/dev/stune/' in migrated:
                            raise ValueError(f'Unexpected scheduling input in {path}')
                        updated[path] = changes
                        encoded = migrated.encode()
                        member.size = len(encoded)
                        member.pax_headers.pop('size', None)
                        data = BytesIO(encoded)
                after.addfile(member, data)
    if updated.keys() != FILES or not checked_profiles:
        raise ValueError('Missing scheduling inputs')
    temporary.replace(WORK / 'system.tar')
    (WORK / 'init-migration.json').write_text(json.dumps(updated, indent=2) + '\n')
    print(f'Migrated {sum(map(len, updated.values()))} service definitions', flush=True)


if __name__ == '__main__':
    main()
