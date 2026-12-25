"""仅修复首设用户体验计划页面的 next_btn 类型。"""
import argparse
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from build_r46_overlays import FRAMEWORK, PINS, _compile, sign
from prepare_dsu_r18 import WORK
from stage_r45_system import _check_source

GUIDE = 'system/priv-app/HnStartupGuide/HnStartupGuide.apk'
HNEXT = 'system/framework/framework-res-hnext.apk'
LAYOUT = 'res/layout/page_user_improvement_abroad.xml'
OUTPUT = 'MarblePortGuideR47-unsigned.apk'
UNSIGNED = {OUTPUT: 'f751a9579d5ad8ca964ade4fa805968dd5619d5138447d7197603719d6673a85'}
LAYOUT_SHA256 = '4fea1e3a861a0c9b491ec5f5e494c9c4172dd3f82835783432f05cc03f2e5e7c'
INPUTS = {
    FRAMEWORK: PINS[FRAMEWORK],
    HNEXT: '618f0d178321581ed0d3f280cc819e39c5198b62ff98753b88911f5576c0c0ae',
    GUIDE: 'd474cbc7e3446a89b906f069639fb9fbe57fa607090d6d478f8764f591197cc3',
}


def build(destination: Path):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        root = Path(tmp)
        for name, pin in INPUTS.items():
            data = subprocess.check_output(['dump.erofs', '--cat', '--path=/' + name,
                                            WORK / 'r46-compat-trial/system.img'])
            _check_source(data, pin, name)
            (root / Path(name).name).write_bytes(data)
        (root / 'AndroidManifest.xml').write_text('''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="local.marble.port.guide.r47">
    <uses-sdk android:minSdkVersion="30" android:targetSdkVersion="36" />
    <overlay android:targetPackage="com.hihonor.hnstartupguide" android:isStatic="true" android:priority="570" />
    <application android:hasCode="false" />
</manifest>\n''')
        (root / LAYOUT).parent.mkdir(parents=True)
        layout = (Path(__file__).parent / 'guide-r47' / LAYOUT).read_bytes()
        _check_source(layout, LAYOUT_SHA256, LAYOUT)
        (root / LAYOUT).write_bytes(layout)
        pending = root / 'unsigned'
        pending.mkdir()
        _compile(root, root / Path(FRAMEWORK).name, pending / OUTPUT, '-I', root / Path(HNEXT).name,
                 '-I', root / Path(GUIDE).name, '--package-id', '0x80')
        _check_source((pending / OUTPUT).read_bytes(), UNSIGNED[OUTPUT], OUTPUT)
        pending.rename(destination)
    return destination / OUTPUT


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sign', action='store_true', help='使用项目原证书签名已编译的向导候选')
    directory = WORK / 'r47-guide'
    if parser.parse_args().sign:
        sign(directory, WORK / 'r41/about/about-r41-key.jks', pins=UNSIGNED)
    else:
        print(build(directory))
