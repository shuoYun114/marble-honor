"""Verify EROFS repacking preserved every inode's data, ownership, mode and security xattrs."""
import hashlib
from itertools import chain
import json
import os
from pathlib import Path
import stat
import sys


def fingerprint(path, *, full_metadata=False):
    st = path.lstat()
    data = None
    if stat.S_ISREG(st.st_mode):
        with path.open('rb') as source:
            data = hashlib.file_digest(source, 'sha256').hexdigest()
    elif stat.S_ISLNK(st.st_mode):
        data = os.readlink(path)
    xattrs = {k: os.getxattr(path, k, follow_symlinks=False).hex()
              for k in os.listxattr(path, follow_symlinks=False)
              if full_metadata or k.startswith('security.')}
    fields = (st.st_mode, st.st_uid, st.st_gid, data, xattrs)
    return fields + (st.st_mtime_ns,) if full_metadata else fields


def inventory(root, *, full_metadata=False):
    entries = {'.': fingerprint(root, full_metadata=full_metadata)}
    for path in root.rglob('*'):
        entries[path.relative_to(root).as_posix()] = fingerprint(path, full_metadata=full_metadata)
    return entries


def _structural_inventory(root):
    links = {}
    devices = {}
    for path in chain((root,), root.rglob('*')):
        info = path.lstat()
        if stat.S_ISDIR(info.st_mode):
            continue
        relative = path.relative_to(root).as_posix()
        if info.st_nlink > 1:
            links.setdefault((info.st_dev, info.st_ino), []).append(relative)
        if stat.S_ISCHR(info.st_mode) or stat.S_ISBLK(info.st_mode):
            devices[relative] = os.major(info.st_rdev), os.minor(info.st_rdev)
    groups = {frozenset(paths) for paths in links.values() if len(paths) > 1}
    return groups, devices


def compare_structure(before, after):
    """Return sorted paths with changed in-tree hard-link groups or device numbers."""
    old_groups, old_devices = _structural_inventory(before)
    new_groups, new_devices = _structural_inventory(after)
    mismatches = {path for group in old_groups ^ new_groups for path in group}
    mismatches.update(path for path in old_devices.keys() | new_devices.keys()
                      if old_devices.get(path) != new_devices.get(path))
    return sorted(mismatches)


if __name__ == '__main__':
    original, base, candidate = map(Path, sys.argv[1:4])
    entry = 'apex/com.android.vndk.v32.apex'
    expected = inventory(original)
    expected[entry] = fingerprint(base / entry)
    if len(sys.argv) == 5:
        mapping = 'etc/selinux/mapping/32.0.cil'
        fragment = Path(sys.argv[4]).read_bytes()
        prefix = (original / mapping).read_bytes().rstrip(b'\n')
        merged = prefix + b'\n\n; A3.3 framework type declarations referenced by the retained vendor policy.\n' + fragment
        st_mode, uid, gid, _, xattrs = expected[mapping]
        expected[mapping] = st_mode, uid, gid, hashlib.sha256(merged).hexdigest(), xattrs
    actual = inventory(candidate)
    errors = [p for p in sorted(actual.keys() | expected.keys()) if actual.get(p) != expected.get(p)]
    print(json.dumps({'compared_paths': len(expected), 'apex_sha256': expected[entry][3], 'mismatch_count':len(errors), 'first_mismatches':errors[:15]}, indent=2))
    sys.exit(bool(errors))
