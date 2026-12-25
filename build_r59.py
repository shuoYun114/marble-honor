"""仅在电脑上从 r58 构建，保留电话框架、短信及原有安全认证逻辑。"""
from dataclasses import replace
from hashlib import file_digest, sha1
import json
from pathlib import Path
from struct import pack_into
import subprocess
import stat
from tempfile import TemporaryDirectory
from zipfile import ZipFile
from zlib import adler32

import build_dsu
import marble_touch_wake as wake
import r46_erofs as erofs
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source, _replace_once

ROOT = Path(__file__).resolve().parent
BASE = ROOT / 'linux-dsu'
OUT = BASE / 'r59-connect'
DSU = 'Marble_MagicOS11_DSU-r59-connect-trial.zip'
SERVICES = 'system/framework/services.jar'
FACE = 'bin/hw/android.hardware.biometrics.face-service.facehal'
GESTURE = '/devices/virtual/touch/touch_dev/gesture_double_tap_enabled'
PROP = 'product_h/etc/prop/local.prop'


def digest(path):
    with path.open('rb') as stream:
        return file_digest(stream, 'sha256').hexdigest()


def patch_services(dex, part):
    result = bytearray(dex)
    if part == 'classes.dex':
        # 系统报告 2D 相机，不声明 3D 或支付能力。仅在 VINTF 有标准 IFace 实例时
        # 启动 FaceService，原有 AuthService 仍负责传感器注册和认证强度判断。
        _check_source(dex, 'd09814997ff1a5178fdc9beb6045bbb6bcfdbcb1dae1a07fd0fb044badf55820', part)
        result[0x6357de:0x6357ee] = bytes.fromhex(
            '6200 c806 7110 8942 0000 0c00 2100 0000')  # IFace.DESCRIPTOR → getDeclaredInstances → length
    else:
        # CrossDeviceService 实际继承 android.pc.ICrossDeviceService$Stub。
        # 直接取同一类型，保留原厂字段查找、调用者校验和全部事务分派代码。
        _check_source(dex, 'cff53cdb0fe2313f5eb09a2a9d8e5621a7a818359ab2b724ef2eb9aa2a214585', part)
        result[0x1634b0:0x1634bc] = bytes.fromhex('1c01 8d01 0000 0000 0000 0000')
    result[12:32] = sha1(result[32:]).digest()
    pack_into('<I', result, 8, adler32(result[12:]))
    return bytes(result)


def system(tree):
    jar = tree / SERVICES
    services = jar.read_bytes()
    for part in ('classes.dex', 'classes4.dex'):
        services = replace_stored_dex(services, part, lambda dex: patch_services(dex, part))
    jar.write_bytes(services)
    (tree / (SERVICES + '.fsv_meta')).write_bytes(metadata(services))
    (tree / wake.PATH).write_bytes(wake.patch((tree / wake.PATH).read_bytes()))
    # HnNearby 和 hnWifiEnhance 在值大于 1 时选择缺失的荣耀扩展 P2P 服务。
    prop = tree / PROP
    prop.write_bytes(_replace_once(prop.read_bytes(), b'msc.wifi.multip2p_capability=2',
                                   b'msc.wifi.multip2p_capability=1', PROP))


def vendor(tree, nodes):
    node, size = nodes[FACE]
    nodes[FACE] = replace(node, attrs={**node.attrs, 'security.selinux': b'u:object_r:hal_face_default_exec:s0'}), size
    with (tree / 'etc/selinux/vendor_file_contexts').open('a') as f:
        f.write(r"""
/(vendor|system/vendor)/bin/hw/android\.hardware\.biometrics\.face-service\.facehal u:object_r:hal_face_default_exec:s0
""")
    rc = tree / 'etc/init/android.hardware.biometrics.face-service.facehal.rc'
    rc.write_bytes(_replace_once(rc.read_bytes(), b'    setenv LD_LIBRARY_PATH',
                                 b'    setenv FACEHAL_ALGORITHM_LIBRARY /vendor/lib64/libjni_stfaceunlock_api.so\n    setenv LD_LIBRARY_PATH', FACE))
    with (tree / 'etc/init/vendor.xiaomi.hw.touchfeature@1.0-service.rc').open('a') as f:
        f.write(f'\non boot\n    chown system system /sys{GESTURE}\n    chmod 0660 /sys{GESTURE}\n')
    with (tree / 'etc/selinux/vendor_sepolicy.cil').open('a') as f:
        f.write(f"""
(genfscon sysfs {GESTURE} (u object_r sysfs_tp_fodstatus ((s0) (s0))))
(allow vendor_init sysfs_tp_fodstatus (file (setattr)))
(allow hal_face_default cameraserver_service_32_0 (service_manager (find)))
(allow hal_face_default cameraserver_32_0 (binder (call transfer)))
(allow cameraserver_32_0 hal_face_default (binder (call transfer)))
(allow hal_face_default cameraserver_32_0 (fd (use)))
""")


def build():
    report = next((BASE / 'DSU').glob('*r58-*.verification.json')).read_bytes()
    _check_source(report, build_dsu.R58_PUBLISHED_REPORT_SHA256, 'r58')
    base = json.loads(report)
    OUT.mkdir(exist_ok=True)
    for part in ('system_ext', 'odm', 'product', 'vendor', 'system'):
        out = OUT / (part + '.img')
        record = out.with_suffix('.json')
        if record.exists() and digest(out) == json.loads(record.read_text())['sha256']:
            continue
        print('构建', part, flush=True)
        with TemporaryDirectory(dir=BASE) as tmp:
            scratch = Path(tmp)
            src = scratch / out.name
            if part == 'system':
                src = wake.IMAGE
            else:
                with ZipFile(BASE / 'DSU' / base['archive']) as z:
                    z.extract(out.name, scratch)
            if digest(src) != base['entries'][out.name]['sha256']:
                raise ValueError(out.name)
            changes = {}
            if part in ('odm', 'system_ext', 'product'):
                src.replace(out)
            else:
                tree = scratch / 'tree'
                nodes = erofs.extract(src, tree)
                old = erofs.fingerprints(nodes, tree)
                if part == 'system':
                    system(tree)
                else:
                    vendor(tree, nodes)
                expected = erofs.fingerprints(nodes, tree)
                changes = {p: expected[p][3] for p in expected if old[p] != expected[p]}
                print(changes, flush=True)
                tar = scratch / 'image.tar'
                erofs.write_tar(nodes, tree, tar)
                candidate = scratch / 'new.img'
                subprocess.run(['mkfs.erofs', '--tar=f', '-zlz4hc,9', '-C4096', '--workers=6',
                                '-T' + str(nodes['.'][0].mtime), '--preserve-mtime', '--quiet',
                                candidate, tar], check=True)
                tar.unlink()
                after = scratch / 'readback'
                actual = erofs.extract(candidate, after)
                if erofs.fingerprints(actual, after) != expected:
                    raise ValueError('分区回读不一致 ' + part)
                candidate.replace(out)
            record.write_text(json.dumps(dict(sha256=digest(out), bytes=out.stat().st_size,
                                               changes=changes), indent=2) + '\n')


def package():
    images = {name: OUT / (name + '.img') for name in build_dsu.IMAGES}
    records = {name + '_a': json.loads(image.with_suffix('.json').read_text()) for name, image in images.items()}
    build_dsu.build_or_verify(BASE / 'DSU', (BASE / 'DSU' / DSU).exists(), images, records, DSU)


def merge_tar():
    # 仅供其它分支在 r58 的两个解包目录上合并，保留每个文件的 SELinux 标签。
    from stage_r50_system import read
    with TemporaryDirectory(dir=OUT) as tmp:
        root = Path(tmp)
        entries = {}
        for part in ('system', 'vendor'):
            image = OUT / (part + '.img')
            nodes = erofs.inventory(image)
            for path, pin in json.loads(image.with_suffix('.json').read_text())['changes'].items():
                target = root / part / path
                node, size = nodes[path]
                if not stat.S_ISREG(node.mode):
                    raise ValueError(path)
                data = read(image, path)
                _check_source(data, pin, path)
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(data)
                entries[part + '/' + path] = node, size
        archive = root / 'r59-connect-merge.tar'
        erofs.write_tar(entries, root, archive)
        archive.replace(OUT / archive.name)


if __name__ == '__main__':
    build()
    package()
    merge_tar()
