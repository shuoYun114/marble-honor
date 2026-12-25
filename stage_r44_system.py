"""r44 system 分区修复：校准顶部红外/光学距离传感器/关闭无效空间音频与FAS报错、修复相机cpuctl权限，并精准回填通用CPU版 VoiceEngine + VisionEngine。"""

from hashlib import sha256
import json
from pathlib import Path
import tarfile

from prepare_dsu_r18 import WORK
from stage_r40_system import LOCAL_PROP_PATH, SYSTEM_LABEL

LOCAL_PROP_R43_SHA256 = 'f52981b9f1cbaf0b90f58b77ef87ac4cd73701428fb0826bb51405499c26b108'
LOCAL_PROP_R44_SHA256 = 'fe77fa3ebadf701f32894f7c7d64a044054fda44ea81d1a1bdce39ac186367b8'

HW_INIT_RC_PATH = 'system/etc/init/hw/init.rc'
HW_INIT_RC_R43_SHA256 = 'e2d65e44f698c6e9cf9136aa397e882097a8d8d03f109415e62e939abf1f182b'
HW_INIT_RC_R44_SHA256 = '06d4d612557ae201b83e235734d0365d6a640029ff967fa31e42ca54b59f3b9e'

AI_MANIFEST_PATH = WORK / 'r44/ai-engines-manifest.json'
AI_MANIFEST_SHA256 = 'b317c1f231cc6daad4dcd0952e493d29cc8724416e652bba1b55dc5158265a5c'
AI_ENGINES = ('VoiceEngine', 'VisionEngine')
SYSTEM_MTIME = 1533657660

_CAMERA_DAEMON_ANCHOR = (
    b'    mkdir /dev/cpuctl/camera-daemon\n'
    b'    chown system system /dev/cpuctl/camera-daemon\n'
    b'    chown system system /dev/cpuctl/camera-daemon/tasks\n'
    b'    chown system system /dev/cpuctl/camera-daemon/cgroup.procs\n'
    b'    chmod 0664 /dev/cpuctl/camera-daemon/tasks\n'
    b'    chmod 0664 /dev/cpuctl/camera-daemon/cgroup.procs\n'
)

_CAMERA_DAEMON_PATCHED = _CAMERA_DAEMON_ANCHOR + (
    b'    chown system system /dev/cpuctl/camera-daemon/cpu.shares\n'
    b'    chmod 0664 /dev/cpuctl/camera-daemon/cpu.shares\n'
)


def is_incompatible_ai_asset(filename: str) -> bool:
    """过滤仅适用于骁龙 8 Elite（SM8750 / HTP V79 / QNN 2.31）的不可用引擎文件。"""
    low = filename.lower()
    return 'sm8750' in low or 'qnn_2_31' in low


def load_ai_manifest(manifest_path: Path = AI_MANIFEST_PATH) -> dict:
    """加载并校验经过哈希锁定的通用 AI 引擎回填清单。"""
    raw = manifest_path.read_bytes()
    digest = sha256(raw).hexdigest()
    if digest != AI_MANIFEST_SHA256:
        raise ValueError(f'AI engines manifest SHA-256 {digest} does not match pin {AI_MANIFEST_SHA256}')
    data = json.loads(raw.decode('utf-8'))
    if not isinstance(data.get('dirs'), list) or not isinstance(data.get('files'), dict):
        raise ValueError('Malformed AI engines manifest')
    for path in data['files']:
        if is_incompatible_ai_asset(Path(path).name):
            raise ValueError(f'Manifest unexpectedly includes incompatible SM8750/QNN asset: {path}')
    return data


def patch_local_prop_r44(content: bytes) -> bytes:
    """在 r43 local.prop 基础上修正顶部红外、关闭超声波距离与空间音频假开关及无效 FAS 调频节点。"""
    digest = sha256(content).hexdigest()
    if digest != LOCAL_PROP_R43_SHA256:
        raise ValueError(f'local.prop SHA-256 {digest} does not match r43 pin {LOCAL_PROP_R43_SHA256}')
    replacements = (
        (b'msc.sensor.ir_back=true\n', b'msc.sensor.ir_back=false\n'),
        (b'msc.sensor.psensor.full_ultrasonic=1\n', b'msc.sensor.psensor.full_ultrasonic=0\n'),
        (b'ro.audio.spatializer_enabled=true\n', b'ro.audio.spatializer_enabled=false\n'),
        (b'msc.perf.fas_enable=2\n', b'msc.perf.fas_enable=0\n'),
    )
    updated = content
    for old, new in replacements:
        if updated.count(old) != 1:
            raise ValueError(f'Expected exactly one {old!r} in local.prop, got {updated.count(old)}')
        updated = updated.replace(old, new, 1)
    if sha256(updated).hexdigest() != LOCAL_PROP_R44_SHA256:
        raise ValueError('Patched local.prop SHA-256 does not match r44 release pin')
    return updated


def patch_hw_init_rc_r44(content: bytes) -> bytes:
    """为 /dev/cpuctl/camera-daemon/cpu.shares 补齐 system 写权限，消除相机 BoostCPUShares 报错。"""
    digest = sha256(content).hexdigest()
    if digest != HW_INIT_RC_R43_SHA256:
        raise ValueError(f'init.rc SHA-256 {digest} does not match r43 pin {HW_INIT_RC_R43_SHA256}')
    if content.count(_CAMERA_DAEMON_ANCHOR) != 1:
        raise ValueError('Expected exactly one camera-daemon cpuctl block in init.rc')
    updated = content.replace(_CAMERA_DAEMON_ANCHOR, _CAMERA_DAEMON_PATCHED, 1)
    if sha256(updated).hexdigest() != HW_INIT_RC_R44_SHA256:
        raise ValueError('Patched init.rc SHA-256 does not match r44 release pin')
    return updated


TRANSFORMS = {
    LOCAL_PROP_PATH: patch_local_prop_r44,
    HW_INIT_RC_PATH: patch_hw_init_rc_r44,
}

EXPECTED_MODIFIED_SHA256 = {
    LOCAL_PROP_PATH: LOCAL_PROP_R44_SHA256,
    HW_INIT_RC_PATH: HW_INIT_RC_R44_SHA256,
}


def append_ai_engines_to_tar(
    archive: tarfile.TarFile,
    honor_product_h_root: Path,
    manifest_path: Path = AI_MANIFEST_PATH,
) -> tuple[list[str], dict[str, str]]:
    """从原厂 product_h 挂载目录流式回填通用版 VoiceEngine 与 VisionEngine 到 system.tar。"""
    manifest = load_ai_manifest(manifest_path)
    dirs = list(manifest['dirs'])
    files = manifest['files']

    for dst_dir in dirs:
        info = tarfile.TarInfo(name=f'./{dst_dir}')
        info.type = tarfile.DIRTYPE
        info.mode = 0o755
        info.uid = 0
        info.gid = 0
        info.uname = 'root'
        info.gname = 'root'
        info.mtime = SYSTEM_MTIME
        info.pax_headers = {'SCHILY.xattr.security.selinux': SYSTEM_LABEL}
        archive.addfile(info)

    added_hashes: dict[str, str] = {}
    for dst_file in sorted(files):
        meta = files[dst_file]
        rel_in_product_h = dst_file.removeprefix('product_h/')
        src_file = honor_product_h_root / rel_in_product_h
        if not src_file.is_file():
            raise FileNotFoundError(f'Missing source AI engine file: {src_file}')
        actual_size = src_file.stat().st_size
        if actual_size != meta['size']:
            raise ValueError(f'Size mismatch at {dst_file}: {actual_size} != {meta["size"]}')
        # 先流式校验源文件哈希再流式写入 tar，防止任何静默损坏
        digest_h = sha256()
        with open(src_file, 'rb') as fh:
            for chunk in iter(lambda: fh.read(1024 * 1024), b''):
                digest_h.update(chunk)
        actual_sha = digest_h.hexdigest()
        if actual_sha != meta['sha256']:
            raise ValueError(f'SHA-256 mismatch at {dst_file}: {actual_sha} != {meta["sha256"]}')
        info = tarfile.TarInfo(name=f'./{dst_file}')
        info.type = tarfile.REGTYPE
        info.mode = 0o644
        info.uid = 0
        info.gid = 0
        info.uname = 'root'
        info.gname = 'root'
        info.mtime = SYSTEM_MTIME
        info.size = actual_size
        info.pax_headers = {'SCHILY.xattr.security.selinux': SYSTEM_LABEL}
        with open(src_file, 'rb') as fh:
            archive.addfile(info, fh)
        added_hashes[dst_file] = actual_sha
    return dirs, added_hashes
