"""仅离线检查体验计划布局。国内正文只有一段，未解决三段索引和协议链接前不提供签名入口。"""

from pathlib import Path
from tempfile import TemporaryDirectory
from xml.etree import ElementTree as ET

from build_about_overlay import ANDROID, tool
from build_r46_overlays import _compile
from build_r47_guide import FRAMEWORK, GUIDE, HNEXT, INPUTS, LAYOUT, LAYOUT_SHA256
from prepare_dsu_r18 import WORK
from stage_r45_system import _check_source
from stage_r50_system import read

IMAGE = WORK / 'r50-tree-trial/system.img'
TUNNEL = 'system/app/HiViewTunnel/HiViewTunnel.apk'
TUNNEL_SHA = '06b796fb85d8438493b4b7ba77912b1abee7f2726f4ff66b150c672fcd6a1d23'
OUTPUT = 'MarblePortGuideR50-layout-only-unsigned.apk'
OUTPUT_SHA = '557753b9896f15666090f0c31266ffe2cb694ca222b6156caf40a4511449e8cb'
PACKAGE = '@*com.hihonor.hnstartupguide:'
TEXT = 'com.hihonor.uikit.phone.hwtextview.widget.HwTextView'


def layout():
    data = (Path(__file__).parent / 'guide-r47' / LAYOUT).read_bytes()
    _check_source(data, LAYOUT_SHA256, LAYOUT)
    root = ET.fromstring(data)
    prefix = '{' + ANDROID + '}'
    content, = [node for node in root.iter('LinearLayout')
                if node.get(prefix + 'id') == PACKAGE + 'id/layout_improve_content']
    for name, bottom in (('customer', 16), ('content_welcome', 8), ('content_service', 0)):
        values = dict(id=PACKAGE + 'id/' + name, textSize=PACKAGE + 'dimen/magic_text_size_body1',
                      layout_width='match_parent', layout_height='wrap_content',
                      layout_marginStart=PACKAGE + 'dimen/layout_margin_24',
                      layout_marginEnd=PACKAGE + 'dimen/layout_margin_24')
        if bottom:
            values['layout_marginBottom'] = PACKAGE + 'dimen/layout_margin_' + str(bottom)
        if name != 'customer':
            values['lineSpacingMultiplier'] = '1.1'
        ET.SubElement(content, TEXT, {prefix + key: value for key, value in values.items()})
    ET.indent(root, space='    ')
    return ET.tostring(root, encoding='utf-8')


def build(destination):
    return compile_layout(destination, OUTPUT, OUTPUT_SHA)


def compile_layout(destination, output, digest, *, condition=False):
    if destination.exists() or destination.is_symlink():
        raise FileExistsError(destination)
    with TemporaryDirectory(dir=destination.parent) as tmp:
        root = Path(tmp)
        for path, pin in INPUTS.items():
            data = read(IMAGE, path)
            _check_source(data, pin, path)
            (root / Path(path).name).write_bytes(data)
        (root / LAYOUT).parent.mkdir(parents=True)
        (root / LAYOUT).write_bytes(layout())
        manifest = '''<manifest xmlns:android="http://schemas.android.com/apk/res/android" package="local.marble.port.guide.r50">
    <uses-sdk android:minSdkVersion="30" android:targetSdkVersion="36" />
    <overlay android:targetPackage="com.hihonor.hnstartupguide" android:isStatic="true" android:priority="600" />
    <application android:hasCode="false" />
</manifest>\n'''
        if condition:
            tree = ET.fromstring(manifest)
            overlay = tree.find('overlay')
            overlay.set('{' + ANDROID + '}requiredSystemPropertyName', 'ro.product.locale.region')
            overlay.set('{' + ANDROID + '}requiredSystemPropertyValue', 'US')
            manifest = ET.tostring(tree, encoding='unicode')
        (root / 'AndroidManifest.xml').write_text(manifest)
        pending = root / 'layout-only'
        pending.mkdir()
        _compile(root, root / Path(FRAMEWORK).name, pending / output, '-I', root / Path(HNEXT).name,
                 '-I', root / Path(GUIDE).name, '--package-id', '0x80')
        _check_source((pending / output).read_bytes(), digest, output)
        pending.rename(destination)
    return destination / output


if __name__ == '__main__':
    print('仅供布局检查，未解决国内版正文分段问题，禁止作为完整修复集成。')
    print(build(WORK / 'r50-guide-layout'))
