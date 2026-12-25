"""MarblePortAboutR63.apk 使用独立的 RSA-3072 密钥和 v3 签名，证书与 r45 不同。"""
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
PATH = 'overlay/MarblePortAboutR63.apk'
APK = Path(__file__).resolve().parent / 'about-r63' / PATH
# 锁定已验签的整包摘要，包含本次签名。
TARGET = '6c3eb3b94bbb1bc661a554963ca7b45474c175184d4292be0bf7055de95ca893'


DASH = 'res/xml/port_system_dashboard.xml'
DASH_ITEM = '    <item target="xml/hw_system_dashboard_fragment" value="@xml/port_system_dashboard" />\n'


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
                expected = expected.replace('local.marble.port.about.r45', 'local.marble.port.about.r63')
                expected = expected.replace('priority(0x0101001c)=550', 'priority(0x0101001c)=630')
            if path == PORT_INFO_PATH:
                summary = 'summary(0x010101e9)="r45" (Raw: "r45")'
                if expected.count(summary) != 1:
                    raise ValueError('移植版本字段不唯一')
                expected = expected.replace(summary, summary.replace('r45', 'r63'))
            actual = tool('aapt2', 'dump', 'xmltree', apk, '--file', path)
            if path == PORT_MAP_PATH:
                extra = ('    E: item (line=3)\n'
                         '      A: target="xml/hw_system_dashboard_fragment" (Raw: "xml/hw_system_dashboard_fragment")\n'
                         '      A: value=@0x80010002\n')
                if not actual.endswith(extra):
                    raise ValueError('系统和更新覆盖映射不符')
                actual = actual.removesuffix(extra)
            if actual != expected:
                raise ValueError(f'覆盖包节点不符 {path}')
            trees[path] = re.sub(r' \(line=\d+\)$', '', actual, flags=re.M).replace(
                'http://schemas.android.com/apk/res/android:', 'android:').splitlines()
        ids = {m[2]: '@' + m[1] for line in tool('aapt2', 'dump', 'resources', apk).splitlines()
               if (m := RESOURCE.match(line))}
        if ids.get('xml/port_system_dashboard') != '@0x80010002':
            raise ValueError('系统和更新资源编号不符')
        original = Path(tmp) / 'Settings.apk'
        original.write_bytes(Image(BASE).dump(SETTINGS))
        _check_source(original.read_bytes(), PINS[SETTINGS], SETTINGS)
        def lines(source, path):
            dump = tool('aapt2', 'dump', 'xmltree', source, '--file', path)
            return [re.sub(r' \(line=\d+\)$', '', row).replace('/apk/prv/res/', '/apk/res/')
                    for row in dump.splitlines() if not row.lstrip().startswith('N: ')]
        expected = lines(original, 'res/xml/hw_system_dashboard_fragment.xml')
        idx = next(i for i, row in enumerate(expected) if 'key(0x010101e8)="dashboard_spacer_develop"' in row)
        prefix = 'http://schemas.android.com/apk/res/android:'
        expected[idx + 1:idx + 1] = [
            '            E: com.hihonor.settingslib.preference.ArrowPreference',
            f'              A: {prefix}title(0x010101e1)="Hook" (Raw: "Hook")',
            f'              A: {prefix}key(0x010101e8)="marble_hook_settings" (Raw: "marble_hook_settings")',
            '                E: intent',
            f'                  A: {prefix}targetPackage(0x01010021)="cn.syhx.marblehook.settings" (Raw: "cn.syhx.marblehook.settings")',
            f'                  A: {prefix}action(0x0101002d)="android.intent.action.MAIN" (Raw: "android.intent.action.MAIN")',
            f'                  A: {prefix}targetClass(0x0101002f)="cn.syhx.marblehook.settings.MainActivity" (Raw: "cn.syhx.marblehook.settings.MainActivity")']
        if lines(apk, DASH) != expected:
            raise ValueError('系统和更新页面存在计划外改动')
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
                data = _replace_once(data, b'.about.r45"', b'.about.r63"', path)
                data = _replace_once(data, b'priority="550"', b'priority="630"', path)
            elif path == PORT_INFO_PATH:
                data = _replace_once(data, b'android:summary="r45"', b'android:summary="r63"', path)
            elif path == PORT_MAP_PATH:
                data = _replace_once(data, b'</overlay>', DASH_ITEM.encode() + b'</overlay>', path)
            (root / path).write_bytes(data)
        (root / DASH).write_bytes((APK.parent.parent / Path(DASH).name).read_bytes())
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
                        '-dname', 'CN=Marble About r63', '-alias', 'about-r63', '-keystore', key,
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
