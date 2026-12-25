"""Adapt Honor init's freezer and block I/O setup for the marble DSU."""
from io import BytesIO
import json
from pathlib import Path
import tarfile
from tempfile import TemporaryDirectory

from inspect_dsu_inputs import R16_REPORT, load_json, verify_image
from prepare_dsu_r11_system import FREEZER_VALUES, PROFILE_PATH
from prepare_dsu_r7_product import ROOT

RELEASE = 'r17'
WORK = ROOT / 'work/dsu' / RELEASE
SOURCE = ROOT / 'work/dsu/r15/system.tar'
INIT_PATH = 'system/etc/init/hw/init.rc'
CGROUPS_PATH = 'system/etc/cgroups.json'
MODIFIED_PATHS = sorted({INIT_PATH})
LEGACY_INIT_COMMANDS = (
    b'chmod 0664 /dev/freezer/cgroup.procs',
    # The saved Lunaris kernel config has CONFIG_BLK_CGROUP_IOPRIO disabled.
    b'write /dev/blkio/background/blkio.prio.class restrict-to-be',
)
BLKIO_PROFILES = {
    'BlkioFg': 'foreground',
    'BlkioKbg': 'key-background',
    'BlkioSbg': 'system-background',
    'BlkioTapp': 'top-app',
}
BLKIO_ANCHOR = b'chmod 0664 /dev/blkio/background/cgroup.procs'


def blkio_setup_commands():
    commands = []
    for group in BLKIO_PROFILES.values():
        path = f'/dev/blkio/{group}'
        commands.extend((f'mkdir {path}', f'chown system system {path}'))
        for node in ('tasks', 'cgroup.procs'):
            commands.extend((f'chown system system {path}/{node}', f'chmod 0664 {path}/{node}'))
    return commands


def patch_init(content):
    """Adapt the exact commands in the unconditional on init action."""
    lines = content.splitlines(keepends=True)
    section = []
    matches = {command: [] for command in (*LEGACY_INIT_COMMANDS, BLKIO_ANCHOR)}
    group_paths = {f'/dev/blkio/{group}'.encode() for group in BLKIO_PROFILES.values()}
    continued = False
    for index, line in enumerate(lines):
        command = line.strip(b' \t\r\n')
        words = command.split()
        if not continued and words and words[0] in (b'on', b'service', b'import'):
            section = words
        if command in matches:
            matches[command].append((index, not continued and section == [b'on', b'init']))
        if not continued and len(words) >= 2 and words[0] == b'mkdir' and words[1] in group_paths:
            raise ValueError(f'Block I/O group already created in {INIT_PATH}: {words[1].decode()}')
        continued = line.rstrip(b'\r\n').endswith(b'\\') and (
            continued or not command.startswith(b'#'))
    locations = {}
    for command, occurrences in matches.items():
        if len(occurrences) != 1 or not occurrences[0][1]:
            raise ValueError(f'Expected exactly one {command.decode()} command under on init in {INIT_PATH}')
        locations[command] = occurrences[0][0]
    anchor = locations[BLKIO_ANCHOR]
    anchor_line = lines[anchor]
    indent = anchor_line[:len(anchor_line) - len(anchor_line.lstrip(b' \t'))]
    line_ending = b'\r\n' if anchor_line.endswith(b'\r\n') else b'\n'
    additions = [indent + command.encode() + line_ending for command in blkio_setup_commands()]
    lines[anchor] = anchor_line.rstrip(b'\r\n') + line_ending + b''.join(additions)
    removed = {locations[command] for command in LEGACY_INIT_COMMANDS}
    return b''.join(line for index, line in enumerate(lines) if index not in removed)


def verify_cgroups(content):
    # The extracted Honor cgroups.json registers freezer at the v2 root.
    config = json.loads(content)
    unified = config['Cgroups2']
    blkio_mounts = [row['Path'] for row in config['Cgroups'] if row['Controller'] == 'blkio']
    if blkio_mounts != ['/dev/blkio']:
        raise ValueError(f'Expected a single v1 blkio mount at /dev/blkio in {CGROUPS_PATH}')
    freezer = [row for row in unified['Controllers'] if row['Controller'] == 'freezer']
    legacy_freezer = any(
        row['Controller'] == 'freezer' or row['Path'].rstrip('/') == '/dev/freezer'
        for row in config['Cgroups']
    )
    if (unified['Path'] != '/sys/fs/cgroup'
            or freezer != [{'Controller': 'freezer', 'Path': '.'}]
            or legacy_freezer):
        raise ValueError(f'Expected freezer only at the cgroup v2 root in {CGROUPS_PATH}')


def verify_task_profiles(content):
    config = json.loads(content)
    freezer = [row for row in config['Attributes'] if row['Name'] == 'FreezerState']
    if freezer != [{'Name': 'FreezerState', 'Controller': 'freezer', 'File': 'cgroup.freeze'}]:
        raise ValueError(f'Expected a unique cgroup v2 FreezerState attribute in {PROFILE_PATH}')
    # Honor already defines Frozen/Unfrozen with numeric strings. r11 updates both legacy names.
    values = {'Frozen': '1', 'Unfrozen': '0', **{name: new for name, (_, new) in FREEZER_VALUES.items()}}
    for name, value in values.items():
        profiles = [row['Actions'] for row in config['Profiles'] if row['Name'] == name]
        expected = {'Name': 'SetAttribute', 'Params': {'Name': 'FreezerState', 'Value': value}}
        if profiles != [[expected]]:
            raise ValueError(f'Expected a unique {name} profile that sets FreezerState to {value}')
    for name, group in BLKIO_PROFILES.items():
        profiles = [row['Actions'] for row in config['Profiles'] if row['Name'] == name]
        expected = {'Name': 'JoinCgroup', 'Params': {'Controller': 'blkio', 'Path': group}}
        if profiles != [[expected]]:
            raise ValueError(f'Expected {name} to join blkio/{group} in {PROFILE_PATH}')


CONFIG_CHECKS = {CGROUPS_PATH: verify_cgroups, PROFILE_PATH: verify_task_profiles}


def verify_r16_image(image):
    """Verify the r15 system image reused in the r16 DSU and print its file identity."""
    pin = load_json(R16_REPORT)['entries']['system.img']
    verify_image(image, 'work/dsu/r15/system.img', pin['bytes'], pin['sha256'])


def main():
    WORK.mkdir(exist_ok=True)
    expected_paths = {INIT_PATH, *CONFIG_CHECKS}
    seen = set()
    chunk_size = 4 << 20
    with TemporaryDirectory(dir=WORK) as staging:
        pending = Path(staging) / 'system.tar'
        with tarfile.open(SOURCE, 'r|', bufsize=chunk_size) as before:
            with tarfile.open(pending, 'w|', format=tarfile.PAX_FORMAT, bufsize=chunk_size,
                              copybufsize=chunk_size) as after:
                for member in before:
                    path = member.name.removeprefix('./')
                    data = before.extractfile(member) if member.isfile() else None
                    if path in expected_paths:
                        if path in seen or data is None:
                            raise ValueError(f'Expected exactly one regular file at {path} in the r15 tar')
                        seen.add(path)
                        content = data.read()
                        if path == INIT_PATH:
                            content = patch_init(content)
                            member.size = len(content)
                            member.pax_headers.pop('size', None)
                        else:
                            CONFIG_CHECKS[path](content)
                        data = BytesIO(content)
                    after.addfile(member, data)
        if seen != expected_paths:
            raise ValueError(f'Missing expected files in the r15 tar: {sorted(expected_paths - seen)}')
        pending.replace(WORK / 'system.tar')


if __name__ == '__main__':
    main()
