"""仅适用于 r50 现有 US 地区属性对应的三段体验计划正文。"""

import argparse

import build_r50_guide as guide
from build_r46_overlays import sign
from r46_nfc import DEFAULT_PROP, PATCHES
from stage_r45_system import _check_source

OUTPUT = 'MarblePortGuideR50-unsigned.apk'
UNSIGNED = {OUTPUT: 'd85658df86428393bd1ec88fae7775af12fc331f65f2a0425b67897c6a8cdcc4'}
DIRECTORY = guide.WORK / 'r50-guide-us'


def check_inputs():
    props = guide.read(guide.IMAGE, DEFAULT_PROP)
    _check_source(props, PATCHES[DEFAULT_PROP][1], DEFAULT_PROP)
    if b'ro.product.locale.region=US' not in props.splitlines():
        raise ValueError('该布局仅匹配 US 地区属性')
    _check_source(guide.read(guide.IMAGE, guide.TUNNEL), guide.TUNNEL_SHA, guide.TUNNEL)
    _check_source(guide.read(guide.IMAGE, guide.GUIDE), guide.INPUTS[guide.GUIDE], guide.GUIDE)


def build(destination):
    check_inputs()
    return guide.compile_layout(destination, OUTPUT, UNSIGNED[OUTPUT], condition=True)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--sign', action='store_true', help='用项目证书签名受地区条件限制的布局')
    if parser.parse_args().sign:
        check_inputs()
        sign(DIRECTORY, guide.WORK / 'r41/about/about-r41-key.jks', pins=UNSIGNED)
    else:
        print(build(DIRECTORY))
