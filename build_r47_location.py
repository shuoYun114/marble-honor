"""构建仅替换网络定位供应方的独立资源候选，不自动安装或签名。"""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from build_about_overlay import tool
from build_dsu import r47_baseline
from build_r46_overlays import FRAMEWORK, PINS, _compile, sign
from prepare_dsu_r18 import WORK
from stage_r45_system import _check_source

OUTPUT = 'MarblePortNetworkLocationR47-unsigned.apk'
UNSIGNED = {OUTPUT: '893eaf2da527578b632950346e5d79ead6ca94dfced9c37574ca25dfd7ba3f43'}
TARGET = 'com.qualcomm.location'
KEY = 'config_networkLocationProviderPackageName'
INPUTS = {
    'system': (FRAMEWORK, PINS[FRAMEWORK]),
    'system_ext': ('priv-app/com.qualcomm.location/com.qualcomm.location.apk',
                   '2963856e5db2bc61d4eb6a254ab13ac754c6d6a03a4979108667679e5e4bdd62'),
    'vendor': ('etc/vintf/manifest/vendor.qti.gnss-service.xml',
               'e888e7fc21217930f93977a988e214079a378be0eac3df57b9236ecb6cd7f4c7'),
}


def build(destination: Path):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    images, _, _ = r47_baseline()
    with TemporaryDirectory(dir=destination.parent) as d:
        root = Path(d)
        for part, (name, digest) in INPUTS.items():
            data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + name, images[part]])
            _check_source(data, digest, name)
            (root / Path(name).name).write_bytes(data)
        hal = ET.parse(root / 'vendor.qti.gnss-service.xml').find('hal')
        if hal is None or hal.findtext('name') != 'vendor.qti.gnss' or hal.findtext('fqname') != 'ILocAidlGnss/default':
            raise ValueError('缺少高通定位接口')
        manifest = tool('aapt2', 'dump', 'xmltree', root / 'com.qualcomm.location.apk',
                        '--file', 'AndroidManifest.xml')
        if not any('.izatprovider.NetworkLocationService"' in service and
                   'com.android.location.service.v3.NetworkLocationProvider"' in service and
                   'exported(0x01010010)=true' in service for service in manifest.split('E: service ')):
            raise ValueError('缺少高通网络定位 v3 服务')
        resources = root / 'res/values'
        resources.mkdir(parents=True)
        (resources / 'config.xml').write_text(
            f'<resources><string name="{KEY}" translatable="false">{TARGET}</string></resources>\n')
        (root / 'AndroidManifest.xml').write_text('''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="local.marble.port.networklocation.r47">
    <uses-sdk android:minSdkVersion="30" android:targetSdkVersion="36" />
    <overlay android:targetPackage="android" android:isStatic="true" android:priority="570" />
    <application android:hasCode="false" />
</manifest>\n''')
        pending = root / 'unsigned'
        pending.mkdir()
        _compile(root, root / 'framework-res.apk', pending / OUTPUT)
        _check_source((pending / OUTPUT).read_bytes(), UNSIGNED[OUTPUT], OUTPUT)
        pending.rename(destination)
    return destination / OUTPUT


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sign', action='store_true', help='使用项目原证书签名已编译的定位候选')
    directory = WORK / 'r47-location'
    if parser.parse_args().sign:
        sign(directory, WORK / 'r41/about/about-r41-key.jks', pins=UNSIGNED)
    else:
        print(build(directory))
