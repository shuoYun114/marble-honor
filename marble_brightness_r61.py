"""r61 自动亮度与亮度滑条满量程校准（解除 HBM 半残截断并校准 marble 线性面板曲线）。"""
from hashlib import sha256
import math
from pathlib import Path
from xml.etree import ElementTree as ET

from stage_r45_system import _check_source, _replace_once

DISPLAY_MAIN = 'etc/displayconfig/display_id_4630946370515662721.xml'
DISPLAY_ALT = 'etc/displayconfig/display_id_4630946480857061761.xml'
LABC_PATH = 'product_h/etc/xml/lcd/LABCConfig.xml'

DISPLAY_SOURCES = {
    DISPLAY_MAIN: 'c079ed773bebd979b342ba083ee1f01447eb31d24dc48a7b36736abbf162d23b',
    DISPLAY_ALT: 'e6f49748b83d4ad6f4e0d461e8a1c5b6ff5e2582fc306dfad6bfbb84849a8c4b',
}
DISPLAY_TARGETS = {
    DISPLAY_MAIN: '29d9030b91889e554944bd3c2d9fd9e71a5514b59d85cdab705dcab33e83ce06',
    DISPLAY_ALT: 'c857eb0df338e35c4a0fe3fad209fb3b35a9d9bb80d7a9a4f4d18a747af66a25',
}
LABC_SOURCE = '4e7f4abd527cf32ce5623822b94dc5d5cab719c2a11181f30f44585915e402a4'
LABC_TARGET = '58871e53c8c6f4f31583309176eefa41f3c9eb3d02ba9efc75d2f8a61b3b0466'

_HBM_OLD = b'<highBrightnessMode enabled="true">'
_HBM_NEW = b'<highBrightnessMode enabled="false">'

_MAIN_CURVE = (
    (0, 10),
    (1, 12),
    (2, 15),
    (3, 18),
    (5, 24),
    (20, 42),
    (50, 56),
    (100, 72),
    (200, 88),
    (400, 110),
    (1000, 140),
    (2000, 172),
    (3000, 198),
    (5000, 225),
    (10000, 248),
    (40000, 255),
    (70000, 255),
)

_COVER_CURVE = (
    (0, 12),
    (1, 14),
    (2, 17),
    (3, 20),
    (5, 26),
    (20, 46),
    (50, 60),
    (100, 76),
    (200, 92),
    (400, 114),
    (1000, 144),
    (2000, 176),
    (3000, 202),
    (5000, 228),
    (10000, 248),
    (40000, 255),
    (70000, 255),
)

_VALID_RANGE_CURVE = (
    (0, 4, 100),
    (1, 4, 105),
    (2, 4, 110),
    (3, 4, 115),
    (4, 4, 120),
    (5, 6, 130),
    (20, 10, 160),
    (50, 15, 180),
    (400, 25, 215),
    (1000, 40, 235),
    (3000, 80, 255),
    (5000, 110, 255),
    (10000, 150, 255),
    (40000, 200, 255),
    (70000, 200, 255),
)

_COMFORT_RANGE_CURVE = (
    (0, 6, 24),
    (1, 8, 28),
    (2, 10, 32),
    (3, 12, 36),
    (4, 14, 40),
    (5, 16, 46),
    (10, 20, 54),
    (20, 28, 68),
    (50, 38, 84),
    (100, 48, 104),
    (200, 60, 124),
    (400, 76, 150),
    (1000, 100, 185),
    (2000, 128, 215),
    (3000, 152, 235),
    (5000, 180, 250),
    (10000, 205, 255),
    (40000, 225, 255),
    (70000, 225, 255),
)

_NIT_CURVE = (
    (4, 2),
    (128, 500),
    (255, 1000),
)

_WINDOW_MAPPING_CURVE = (
    (4, 4),
    (45, 45),
    (64, 64),
    (179, 179),
    (191, 191),
    (204, 204),
    (217, 217),
    (230, 230),
    (242, 242),
    (255, 255),
)


def _format_block(tag: str, points) -> bytes:
    """按 LABCConfig 原有缩进与 LF 换行格式拼装点集 XML 块。"""
    lines = [f'    <{tag}>']
    for pt in points:
        joined = ','.join(str(v) for v in pt)
        lines.append(f'        <Point>{joined}</Point>')
    lines.append(f'    </{tag}>')
    return ('\n'.join(lines) + '\n').encode('utf-8')


def _replace_block(content: bytes, tag: str, points) -> bytes:
    """定位唯一 XML 标签块并整体替换为校准后的点集。"""
    start_marker = f'    <{tag}>\n'.encode('utf-8')
    end_marker = f'    </{tag}>\n'.encode('utf-8')
    if content.count(start_marker) != 1 or content.count(end_marker) != 1:
        raise ValueError(f'LABCConfig 中 <{tag}> 区块不唯一')
    start = content.index(start_marker)
    end = content.index(end_marker, start) + len(end_marker)
    return content[:start] + _format_block(tag, points) + content[end:]


def validate_display_xml(content: bytes, path: str) -> None:
    """校验面板配置 XML 合法、关闭 AOSP HBM 截断且保留 459 DPI 与 2..1000 nits 映射。"""
    root = ET.fromstring(content)
    hbm = root.find('highBrightnessMode')
    if hbm is None or hbm.attrib.get('enabled') != 'false':
        raise ValueError(f'{path} 未正确关闭 AOSP highBrightnessMode')
    density = root.find('./densityMapping/density/density')
    if density is None or density.text != '459':
        raise ValueError(f'{path} 面板密度已漂移')
    nits = [float(p.find('nits').text) for p in root.findall('./screenBrightnessMap/point')]
    if nits != [2.0, 500.0, 1000.0]:
        raise ValueError(f'{path} screenBrightnessMap 异常: {nits}')


def _parse_points(root: ET.Element, tag: str, arity: int, *,
                  min_pts: int = 3, max_pts: int | None = 99) -> list[tuple[float, ...]]:
    node = root.find(tag)
    if node is None:
        raise ValueError(f'缺少 <{tag}> 节点')
    pts = []
    for child in node.findall('Point'):
        vals = tuple(float(part.strip()) for part in (child.text or '').split(','))
        if len(vals) != arity or any(not math.isfinite(v) for v in vals):
            raise ValueError(f'<{tag}> 点维度或数值异常: {vals}')
        pts.append(vals)
    if len(pts) < min_pts or (max_pts is not None and len(pts) > max_pts):
        raise ValueError(f'<{tag}> 点数越界: {len(pts)} (允许 {min_pts}..{max_pts})')
    return pts


def validate_labc_xml(content: bytes) -> None:
    """复现 HwBrightnessXmlLoader 关键校验，确保已校准的 7 组曲线与 MaxValidAmbientLux 一致且零拒载（原厂游戏/微信相机等 3 组特殊模式曲线保持不变）。"""
    root = ET.fromstring(content)
    day_min = int(root.findtext('DayModeModifyMinBrightness'))
    day_floor = int(root.findtext('DayModeMinimumBrightness'))
    day_num = int(root.findtext('DayModeModifyNumPoint'))
    manual_max = int(root.findtext('ManualBrightnessMaxLimit'))
    manual_min = int(root.findtext('ManualBrightnessMinLimit'))
    seekbar_max = int(root.findtext('AutoModeSeekBarMaxBrightnessValue'))
    min_nit = float(root.findtext('ScreenBrightnessMinNit'))
    max_nit = float(root.findtext('ScreenBrightnessMaxNit'))
    max_lux = float(root.findtext('MaxValidAmbientLux'))
    if not (math.isfinite(min_nit) and math.isfinite(max_nit) and math.isfinite(max_lux)):
        raise ValueError('亮度或最大照度标量存在非有限数值')
    if not (day_min == 10 and day_floor == 10 and day_num > 0):
        raise ValueError(f'日间最小亮度阈值或修改点数量不符: min={day_min}/{day_floor}, num={day_num}')
    if not (0 < manual_min <= manual_max == 255 and seekbar_max == 255):
        raise ValueError(f'亮度上下限不符: {manual_min}..{manual_max}, seekbar={seekbar_max}')
    if not (0 < min_nit < max_nit == 1000.0):
        raise ValueError(f'屏幕亮度 nits 范围不符: {min_nit}..{max_nit}')
    if max_lux < 40000.0:
        raise ValueError(f'MaxValidAmbientLux 异常偏低: {max_lux}')

    for tag in (
        'DefaultBrightnessPoints',
        'DayModeBrightnessPoints',
        'CoverModeBrighnessLinePoints',
        'DarkThemeModeBrightnessPoints',
        'BrightnessLineForVideoFullScreenMode',
    ):
        pts = _parse_points(root, tag, 2)
        if tag == 'DayModeBrightnessPoints' and day_num > len(pts):
            raise ValueError(f'DayModeModifyNumPoint({day_num}) 超过日间曲线总点数({len(pts)})')
        xs = [p[0] for p in pts]
        ys = [p[1] for p in pts]
        if any(b <= a for a, b in zip(xs, xs[1:])):
            raise ValueError(f'<{tag}> lux 非严格递增')
        if any(b < a for a, b in zip(ys, ys[1:])):
            raise ValueError(f'<{tag}> 亮度非单调递增')
        if xs[0] != 0.0 or xs[-1] != max_lux:
            raise ValueError(f'<{tag}> 首尾 lux 锚点与 MaxValidAmbientLux({max_lux}) 不符: {xs[0]}..{xs[-1]}')
        if ys[0] < day_min or ys[-1] != 255.0:
            raise ValueError(f'<{tag}> 亮度端点不符: {ys[0]}..{ys[-1]}')

    for tag in ('AmbientLuxValidBrightnessPoints', 'ambientLuxComfortableBrightnessPoints'):
        pts = _parse_points(root, tag, 3)
        xs = [p[0] for p in pts]
        if any(b <= a for a, b in zip(xs, xs[1:])):
            raise ValueError(f'<{tag}> lux 非严格递增')
        if xs[0] != 0.0 or xs[-1] != max_lux:
            raise ValueError(f'<{tag}> 首尾 lux 锚点与 MaxValidAmbientLux({max_lux}) 不符: {xs[0]}..{xs[-1]}')
        for x, lo, hi in pts:
            if not (4.0 <= lo <= hi <= 255.0):
                raise ValueError(f'<{tag}> 区间越界 ({x}, {lo}, {hi})')

    nit_pts = _parse_points(root, 'BrightnessLevelToNitLinePoints', 2)
    if nit_pts != [(4.0, 2.0), (128.0, 500.0), (255.0, 1000.0)]:
        raise ValueError(f'BrightnessLevelToNitLinePoints 异常: {nit_pts}')

    win_pts = _parse_points(root, 'BrightnessMappingPointsForWindowBrightness', 2)
    if any(b <= a for a, b in zip((p[0] for p in win_pts), (p[0] for p in win_pts[1:]))):
        raise ValueError('BrightnessMappingPointsForWindowBrightness 输入非严格递增')
    if any(b < a for a, b in zip((p[1] for p in win_pts), (p[1] for p in win_pts[1:]))):
        raise ValueError('BrightnessMappingPointsForWindowBrightness 输出非单调递增')
    if win_pts[0] != (4.0, 4.0) or win_pts[-1] != (255.0, 255.0):
        raise ValueError(f'BrightnessMappingPointsForWindowBrightness 端点未满量程: {win_pts[0]}..{win_pts[-1]}')
    if any(x != y for x, y in win_pts):
        raise ValueError(f'BrightnessMappingPointsForWindowBrightness 存在非 1:1 映射点: {win_pts}')


def patch_display_xml(path: str, content: bytes) -> bytes:
    """关闭单个面板配置中的 AOSP HBM 截断并校验摘要。"""
    if path not in DISPLAY_SOURCES:
        raise ValueError(f'未知面板配置路径: {path}')
    _check_source(content, DISPLAY_SOURCES[path], path)
    updated = _replace_once(content, _HBM_OLD, _HBM_NEW, f'{path} highBrightnessMode')
    validate_display_xml(updated, path)
    target = DISPLAY_TARGETS[path]
    if target is not None and sha256(updated).hexdigest() != target:
        raise ValueError(f'{path} 目标摘要不符: {sha256(updated).hexdigest()}')
    return updated


def patch_labc_xml(content: bytes) -> bytes:
    """校准 LABCConfig.xml 自动亮度曲线与滑条满量程限制并校验摘要。"""
    _check_source(content, LABC_SOURCE, LABC_PATH)
    updated = content
    scalar_replacements = (
        (b'    <DayModeModifyMinBrightness>5</DayModeModifyMinBrightness>\n',
         b'    <DayModeModifyMinBrightness>10</DayModeModifyMinBrightness>\n'),
        (b'    <AutoModeSeekBarMaxBrightnessValue>249</AutoModeSeekBarMaxBrightnessValue>\n',
         b'    <AutoModeSeekBarMaxBrightnessValue>255</AutoModeSeekBarMaxBrightnessValue>\n'),
        (b'    <DayModeMinimumBrightness>5</DayModeMinimumBrightness>\n',
         b'    <DayModeMinimumBrightness>10</DayModeMinimumBrightness>\n'),
        (b'    <ScreenBrightnessMaxNit>1200</ScreenBrightnessMaxNit>\n',
         b'    <ScreenBrightnessMaxNit>1000</ScreenBrightnessMaxNit>\n'),
        (b'    <ManualBrightnessMaxLimit>225</ManualBrightnessMaxLimit>\n',
         b'    <ManualBrightnessMaxLimit>255</ManualBrightnessMaxLimit>\n'),
    )
    for old, new in scalar_replacements:
        updated = _replace_once(updated, old, new, 'LABCConfig 标量项')
    for tag, pts in (
        ('DefaultBrightnessPoints', _MAIN_CURVE),
        ('DayModeBrightnessPoints', _MAIN_CURVE),
        ('CoverModeBrighnessLinePoints', _COVER_CURVE),
        ('DarkThemeModeBrightnessPoints', _MAIN_CURVE),
        ('BrightnessLineForVideoFullScreenMode', _MAIN_CURVE),
        ('AmbientLuxValidBrightnessPoints', _VALID_RANGE_CURVE),
        ('BrightnessLevelToNitLinePoints', _NIT_CURVE),
        ('BrightnessMappingPointsForWindowBrightness', _WINDOW_MAPPING_CURVE),
        ('ambientLuxComfortableBrightnessPoints', _COMFORT_RANGE_CURVE),
    ):
        updated = _replace_block(updated, tag, pts)
    validate_labc_xml(updated)
    if LABC_TARGET is not None and sha256(updated).hexdigest() != LABC_TARGET:
        raise ValueError(f'{LABC_PATH} 目标摘要不符: {sha256(updated).hexdigest()}')
    return updated


def apply_product(tree: Path) -> None:
    """向解压后的 product 分区应用两块面板的 HBM 解锁修复。"""
    for rel in (DISPLAY_MAIN, DISPLAY_ALT):
        target = tree / rel
        target.write_bytes(patch_display_xml(rel, target.read_bytes()))


def apply_system(tree: Path) -> None:
    """向解压后的 system 分区应用 LABCConfig.xml 自动亮度校准。"""
    target = tree / LABC_PATH
    target.write_bytes(patch_labc_xml(target.read_bytes()))
