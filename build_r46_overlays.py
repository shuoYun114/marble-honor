"""离线构建 r46 的两个资源覆盖包。"""

import argparse
from hashlib import sha256
import os
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import subprocess
from zipfile import ZipFile

from build_about_overlay import PORT_INFO_PATH, PORT_MAP_PATH, SETTINGS_SHA256, tool
from build_refresh_apk import PASSWORD_ENV
from prepare_dsu_r18 import WORK
from stage_r45_product import ABOUT_R45_SHA256
from stage_r45_system import _check_source


FRAMEWORK = 'system/framework/framework-res.apk'
SYSTEMUI = 'system/priv-app/SystemUI/SystemUI.apk'
SETTINGS = 'system/priv-app/Settings/Settings.apk'
PINS = {
    FRAMEWORK: '5e9fe887d7305361a417869c45c8c9d966db0d1e7df46f6aa584baa168677465',
    SYSTEMUI: '4fb28153c2c3e87cd64932b87a5f29645684d37b45d8023e20645a1bcd96755b',
    SETTINGS: SETTINGS_SHA256,
}
ABOUT = {
    'AndroidManifest.xml': '522af4ab07cd916653be4bef1578a060aff90e8366a8b310bb9396e96e48b516',
    'res/xml/port_device_info_settings.xml': '7ca7620a2542d3496b8d02e414975aa3608bff1be226253ede98c73f1d0d8c77',
    'res/xml/port_resources_map.xml': 'fdfd56908b6d801115e78e9d9379a692741248055d8c64187761a4e8c8a43c81',
}
# 竖屏下 parent 为 [23, 94]，按 94 px 安全区中线取最近的整像素边距。
PORTRAIT_MARGIN = '12px'
UNSIGNED = {
    'MarblePortSystemUIR46-unsigned.apk': '82cbbb31c935efa9900f5972790020f5058bb79dea6020a86c321e803c3653b9',
    'MarblePortAboutR46-unsigned.apk': '5e53ba6471853fecc638b928c4ae5a5db258418d078f72aec935bec4ff6560a8',
}
CERT = 'a87486b112e3bb7203e452eebdaffff1cda28eec46ef4929cb16eeeec3ca6720'


def _compile(root, framework, output, *args):
    compiled = root / 'compiled.zip'
    tool('aapt2', 'compile', '--dir', root / 'res', '-o', compiled)
    tool('aapt2', 'link', '-I', framework, '--manifest', root / 'AndroidManifest.xml',
         '--no-resource-deduping', '--no-resource-removal', *args, '-o', output, compiled)


def verify_about(about):
    # r45 已移除整组 DeviceFeatureInfoPreference，不能用荣耀原始布局作为比对基线。
    baseline = WORK / 'r45/about/MarblePortAboutR45.apk'
    _check_source(baseline.read_bytes(), ABOUT_R45_SHA256, baseline.name)
    for resource in (PORT_INFO_PATH, PORT_MAP_PATH):
        old = tool('aapt2', 'dump', 'xmltree', baseline, '--file', resource)
        new = tool('aapt2', 'dump', 'xmltree', about, '--file', resource)
        if resource == PORT_INFO_PATH:
            version = 'summary(0x010101e9)="r45" (Raw: "r45")'
            if old.count(version) != 1:
                raise ValueError('r45 关于页版本字段不唯一')
            old = old.replace(version, version.replace('r45', 'r46'))
        if old != new:
            raise ValueError(f'关于页存在非预期差异：{resource}')


def build(destination: Path):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        scratch = Path(tmp)
        root = scratch / 'ui'
        packages = scratch / 'unsigned'
        packages.mkdir()
        for name, digest in PINS.items():
            data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + name, WORK / 'r45/system.img'])
            _check_source(data, digest, name)
            (scratch / Path(name).name).write_bytes(data)
        ui = scratch / 'SystemUI.apk'
        framework = scratch / 'framework-res.apk'
        settings = scratch / 'Settings.apk'
        resources = tool('aapt2', 'dump', 'resources', '--no-values', ui)
        if 'resource 0x7f070272 dimen/capsule_parent_margin_bottom\n' not in resources:
            raise ValueError('SystemUI 胶囊底边距资源不匹配')
        for kind, margin in (('values', '0dp'), ('values-port', PORTRAIT_MARGIN)):
            values = root / 'res' / kind
            values.mkdir(parents=True)
            (values / 'dimens.xml').write_text(
                f'<resources><dimen name="capsule_parent_margin_bottom">{margin}</dimen></resources>\n',
                encoding='utf-8')
        manifest = root / 'AndroidManifest.xml'
        manifest.write_text('''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="local.marble.port.systemui.r46">
    <uses-sdk android:minSdkVersion="30" android:targetSdkVersion="36" />
    <overlay android:targetPackage="com.android.systemui" android:isStatic="true" android:priority="560" />
    <application android:hasCode="false" />
</manifest>\n''', encoding='utf-8')
        output = packages / 'MarblePortSystemUIR46-unsigned.apk'
        _compile(root, framework, output)
        about_root = scratch / 'about'
        (about_root / 'res/xml').mkdir(parents=True)
        for path, pin in ABOUT.items():
            data = (WORK / 'r45/about' / path).read_bytes()
            _check_source(data, pin, path)
            if path == 'AndroidManifest.xml':
                data = data.replace(b'.about.r45"', b'.about.r46"').replace(b'priority="550"', b'priority="560"')
            elif path.endswith('port_device_info_settings.xml'):
                data = data.replace(b'android:summary="r45"', b'android:summary="r46"')
            (about_root / path).write_bytes(data)
        about = packages / 'MarblePortAboutR46-unsigned.apk'
        _compile(about_root, framework, about, '-I', settings, '--package-id', '0x80')
        verify_about(about)
        for path in (output, about):
            _check_source(path.read_bytes(), UNSIGNED[path.name], path.name)
        packages.rename(destination)
    return destination / output.name, destination / about.name


def verify_signed(unsigned: Path, signed: Path, *, pins=UNSIGNED):
    _check_source(unsigned.read_bytes(), pins[unsigned.name], unsigned.name)
    result = tool('apksigner', 'verify', '--print-certs', signed)
    certs = re.findall(r'certificate SHA-256 digest: ([0-9a-f]{64})$', result, re.M)
    if certs != [CERT]:
        raise ValueError(f'{signed.name} 与 r45 项目证书不匹配')
    subprocess.run(['zipalign', '-c', '4', signed], check=True)
    # minSdk 30，使用 v2/v3 签名，不允许新增代码、资源或重复条目。
    with ZipFile(unsigned) as src, ZipFile(signed) as dst:
        if sorted(src.namelist()) != sorted(dst.namelist()) or any(
                src.read(key) != dst.read(key) for key in src.namelist()):
            raise ValueError(f'{signed.name} 签名后内容发生变化')
    return sha256(signed.read_bytes()).hexdigest()


def sign(directory: Path, keystore: Path, *, pins=UNSIGNED):
    if not os.environ.get(PASSWORD_ENV):
        raise ValueError(f'请在本地配置 {PASSWORD_ENV}')
    destination = directory / 'signed'
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with TemporaryDirectory(dir=directory) as tmp:
        pending = Path(tmp) / 'signed'
        pending.mkdir()
        for name, digest in pins.items():
            src = directory / name
            _check_source(src.read_bytes(), digest, name)
            aligned = Path(tmp) / name
            output = pending / name.replace('-unsigned.apk', '.apk')
            subprocess.run(['zipalign', '4', src, aligned], check=True)
            subprocess.run(['apksigner', 'sign', '--ks', keystore, '--ks-pass', f'env:{PASSWORD_ENV}',
                            '--v1-signing-enabled', 'false', '--v4-signing-enabled', 'false',
                            '--out', output, aligned], check=True, stdin=subprocess.DEVNULL)
            print(f'{output.name}: {verify_signed(src, output, pins=pins)}')
        pending.rename(destination)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sign', action='store_true', help='用项目原证书签名已编译的候选包')
    args = parser.parse_args()
    destination = WORK / 'r46-overlays'
    if args.sign:
        sign(destination, WORK / 'r41/about/about-r41-key.jks')
    else:
        for apk in build(destination):
            print(f'待签名：{apk}')
