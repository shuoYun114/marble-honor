"""MarblePortAboutR62.apk 使用独立的 RSA-3072 密钥和 v3 签名，证书与 r45 不同。"""
import os
from pathlib import Path
import re
import secrets
import subprocess
from tempfile import TemporaryDirectory

from build_about_overlay import PORT_INFO_PATH, PORT_MAP_PATH, RESOURCE, tool, verify_resource_map
from build_marble_glass import BASE
from build_r46_overlays import ABOUT, ABOUT_R45_SHA256, FRAMEWORK, PINS, SETTINGS, WORK, _compile
from marble_image import Image
from stage_r45_system import _check_source, _replace_once

OLD = 'overlay/MarblePortAboutR45.apk'
PATH = 'overlay/MarblePortAboutR62.apk'
APK = Path(__file__).resolve().parent / 'about-r62' / PATH
# 锁定已验签的整包摘要，包含本次签名。
TARGET = '465c86afba93da33c0b6a8eaadb90967d35224b4f520db499d006a2f1583f537'


def verify(apk):
    subprocess.run(['zipalign', '-c', '4', apk], check=True)
    subprocess.run(['apksigner', 'verify', apk], check=True)
    with TemporaryDirectory() as tmp:
        old = Path(tmp) / Path(OLD).name
        old.write_bytes(Image(BASE, 'product').dump(OLD))
        _check_source(old.read_bytes(), ABOUT_R45_SHA256, OLD)
        trees = {}
        for path in ('AndroidManifest.xml', PORT_INFO_PATH, PORT_MAP_PATH):
            expected = tool('aapt2', 'dump', 'xmltree', old, '--file', path)
            if path == 'AndroidManifest.xml':
                expected = expected.replace('local.marble.port.about.r45', 'local.marble.port.about.r62')
                expected = expected.replace('priority(0x0101001c)=550', 'priority(0x0101001c)=620')
            if path == PORT_INFO_PATH:
                summary = 'summary(0x010101e9)="r45" (Raw: "r45")'
                if expected.count(summary) != 1:
                    raise ValueError('移植版本字段不唯一')
                expected = expected.replace(summary, summary.replace('r45', 'r62'))
            actual = tool('aapt2', 'dump', 'xmltree', apk, '--file', path)
            if actual != expected:
                raise ValueError(f'覆盖包节点不符 {path}')
            trees[path] = re.sub(r' \(line=\d+\)$', '', actual, flags=re.M).replace(
                'http://schemas.android.com/apk/res/android:', 'android:').splitlines()
        ids = {m[2]: '@' + m[1] for line in tool('aapt2', 'dump', 'resources', apk).splitlines()
               if (m := RESOURCE.match(line))}
        verify_resource_map(trees['AndroidManifest.xml'], trees[PORT_MAP_PATH],
                            ids['xml/port_resources_map'], ids['xml/port_device_info_settings'])


def payload():
    data = APK.read_bytes()
    _check_source(data, TARGET, PATH)
    verify(APK)
    return data


def build():
    """每次重建都会生成新的临时密钥，整包摘要会变化。验签并复核资源后需重新锁定 TARGET。"""
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root / 'res/xml').mkdir(parents=True)
        for path, pin in ABOUT.items():
            data = (WORK / 'r45/about' / path).read_bytes()
            _check_source(data, pin, path)
            if path == 'AndroidManifest.xml':
                data = _replace_once(data, b'.about.r45"', b'.about.r62"', path)
                data = _replace_once(data, b'priority="550"', b'priority="620"', path)
            elif path == PORT_INFO_PATH:
                data = _replace_once(data, b'android:summary="r45"', b'android:summary="r62"', path)
            (root / path).write_bytes(data)
        base = Image(BASE)
        for path in (FRAMEWORK, SETTINGS):
            data = base.dump(path)
            _check_source(data, PINS[path], path)
            (root / Path(path).name).write_bytes(data)
        raw, aligned, signed, key = (root / p for p in ('raw.apk', 'aligned.apk', APK.name, 'trial.p12'))
        _compile(root, root / 'framework-res.apk', raw, '-I', root / 'Settings.apk', '--package-id', '0x80',
                 '--compile-sdk-version-code', '36', '--compile-sdk-version-name', '16')
        subprocess.run(['zipalign', '4', raw, aligned], check=True)
        env = dict(os.environ, RRO_TRIAL=secrets.token_urlsafe(34))
        subprocess.run(['keytool', '-genkeypair', '-keyalg', 'RSA', '-keysize', '3072', '-validity', '10000',
                        '-dname', 'CN=Marble About r62', '-alias', 'about-r62', '-keystore', key,
                        '-storepass:env', 'RRO_TRIAL', '-noprompt'], env=env, check=True)
        subprocess.run(['apksigner', 'sign', '--ks', key, '--ks-pass', 'env:RRO_TRIAL',
                        '--v1-signing-enabled', 'false', '--v4-signing-enabled', 'false', '--out', signed, aligned],
                       stdin=subprocess.DEVNULL, env=env, check=True)
        verify(signed)
        APK.parent.mkdir(parents=True, exist_ok=True)
        with APK.open('xb') as output:
            output.write(signed.read_bytes())


if __name__ == '__main__':
    if APK.exists():
        payload()
    else:
        build()
