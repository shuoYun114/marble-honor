"""r61 自动亮度与亮度滑条满量程校准回归测试。"""
import re
import subprocess
from unittest import TestCase
from xml.etree import ElementTree as ET

from build_marble_glass import BASE
import marble_brightness_r61 as brt


def _cat_erofs(part: str, path: str) -> bytes:
    return subprocess.check_output(['dump.erofs', '--cat', f'--path=/{path}', str(BASE / f'{part}.img')])


def _interp(points, x: float) -> float:
    if x <= points[0][0]:
        return points[0][1]
    for (x0, y0), (x1, y1) in zip(points, points[1:]):
        if x <= x1:
            return y0 + (y1 - y0) * (x - x0) / (x1 - x0)
    return points[-1][1]


def _interp_range(points, x: float) -> tuple[float, float]:
    if x <= points[0][0]:
        return points[0][1], points[0][2]
    for (x0, lo0, hi0), (x1, lo1, hi1) in zip(points, points[1:]):
        if x <= x1:
            t = (x - x0) / (x1 - x0)
            return lo0 + (lo1 - lo0) * t, hi0 + (hi1 - hi0) * t
    return points[-1][1], points[-1][2]


def _slider_pct(level255: float, lo: float = 4.0, hi: float = 255.0, gamma: float = 1.8) -> float:
    clamped = max(lo, min(hi, level255))
    return ((clamped - lo) / (hi - lo)) ** (1.0 / gamma)


class BrightnessR61Tests(TestCase):
    def test_display_configs_disable_hbm_clamp_and_preserve_nits(self):
        for rel in (brt.DISPLAY_MAIN, brt.DISPLAY_ALT):
            raw = _cat_erofs('product', rel)
            # 修前基线启用了 AOSP HBM，必须被校验拒绝
            with self.assertRaises(ValueError):
                brt.validate_display_xml(raw, rel)
            patched = brt.patch_display_xml(rel, raw)
            brt.validate_display_xml(patched, rel)
            # 不可重复叠加
            with self.assertRaises(ValueError):
                brt.patch_display_xml(rel, patched)

    def test_labc_curve_calibration_and_slider_ui_geometry(self):
        raw = _cat_erofs('system', brt.LABC_PATH)
        # 修前基线起点 4 < DayModeModifyMinBrightness(5) 且 ManualBrightnessMaxLimit=225，必须被拒绝
        with self.assertRaises(ValueError):
            brt.validate_labc_xml(raw)
        patched = brt.patch_labc_xml(raw)
        brt.validate_labc_xml(patched)

        root = ET.fromstring(patched)
        main = brt._parse_points(root, 'DefaultBrightnessPoints', 2)
        day = brt._parse_points(root, 'DayModeBrightnessPoints', 2)
        cover = brt._parse_points(root, 'CoverModeBrighnessLinePoints', 2)
        dark = brt._parse_points(root, 'DarkThemeModeBrightnessPoints', 2)
        video = brt._parse_points(root, 'BrightnessLineForVideoFullScreenMode', 2)
        valid = brt._parse_points(root, 'AmbientLuxValidBrightnessPoints', 3)
        comfort = brt._parse_points(root, 'ambientLuxComfortableBrightnessPoints', 3)
        self.assertEqual(main, day)
        self.assertEqual(main, dark)
        self.assertEqual(main, video)

        # 使用全部曲线横坐标的并集做线性插值核验，确保 5 条主曲线均严落入合法与舒适范围
        all_lux = sorted({pt[0] for curve in (main, day, cover, dark, video, valid, comfort) for pt in curve})
        self.assertEqual((all_lux[0], all_lux[-1]), (0.0, float(root.findtext('MaxValidAmbientLux'))))
        for name, curve in (('Default', main), ('Day', day), ('Cover', cover), ('Dark', dark), ('Video', video)):
            for lux in all_lux:
                y = _interp(curve, lux)
                lo_v, hi_v = _interp_range(valid, lux)
                lo_c, hi_c = _interp_range(comfort, lux)
                self.assertGreaterEqual(y, lo_v, f'{name} lux={lux} 低于合法下界')
                self.assertLessEqual(y, hi_v, f'{name} lux={lux} 高于合法上界')
                self.assertGreaterEqual(y, lo_c, f'{name} lux={lux} 低于舒适下界')
                self.assertLessEqual(y, hi_c, f'{name} lux={lux} 高于舒适上界')

        # 复现真机暗室实测 lux=1.8：修前仅 5/255（滑条 4.6% 贴底），修后 >= 14/255（滑条 >= 16%）
        old_root = ET.fromstring(raw)
        old_day = brt._parse_points(old_root, 'DayModeBrightnessPoints', 2)
        self.assertLess(_slider_pct(_interp(old_day, 1.8)), 0.06)
        new_dark = _interp(day, 1.8)
        self.assertGreaterEqual(new_dark, 14.0)
        self.assertGreaterEqual(_slider_pct(new_dark), 0.16)
        self.assertLessEqual(_slider_pct(new_dark), 0.25)

        # 室内 100 lux 滑条处于视觉舒适的中段（45%..55%）
        indoor_pct = _slider_pct(_interp(day, 100.0))
        self.assertGreaterEqual(indoor_pct, 0.45)
        self.assertLessEqual(indoor_pct, 0.55)

        # 满格 100% 滑条（255）及应用窗口亮度映射均不再被 225/249 或 0.475 HBM 截断
        self.assertEqual(int(root.findtext('ManualBrightnessMaxLimit')), 255)
        self.assertEqual(int(root.findtext('AutoModeSeekBarMaxBrightnessValue')), 255)
        win_pts = brt._parse_points(root, 'BrightnessMappingPointsForWindowBrightness', 2)
        self.assertTrue(all(x == y for x, y in win_pts))
        self.assertEqual(win_pts[0], (4.0, 4.0))
        self.assertEqual(win_pts[-1], (255.0, 255.0))
        self.assertAlmostEqual(_slider_pct(255.0), 1.0, places=6)

    def test_labc_rejects_invalid_values_and_endpoint_mismatch(self):
        raw = _cat_erofs('system', brt.LABC_PATH)
        patched = brt.patch_labc_xml(raw)
        bad_cases = [
            ('非单调', patched.replace(b'<Point>20,42</Point>', b'<Point>20,10</Point>', 1)),
            ('NaN节点', patched.replace(b'<Point>20,42</Point>', b'<Point>20,NaN</Point>', 1)),
            ('修改点为0', patched.replace(b'<DayModeModifyNumPoint>2</DayModeModifyNumPoint>',
                                       b'<DayModeModifyNumPoint>0</DayModeModifyNumPoint>', 1)),
            ('修改点超总点数', patched.replace(b'<DayModeModifyNumPoint>2</DayModeModifyNumPoint>',
                                         b'<DayModeModifyNumPoint>18</DayModeModifyNumPoint>', 1)),
            ('最小nit越界', patched.replace(b'<ScreenBrightnessMinNit>2</ScreenBrightnessMinNit>',
                                          b'<ScreenBrightnessMinNit>1001</ScreenBrightnessMinNit>', 1)),
            ('终点不足MaxLux', patched.replace(b'        <Point>70000,255</Point>\n', b'', 1)),
            ('窗口亮度未满量程', patched.replace(
                b'        <Point>255,255</Point>\n    </BrightnessMappingPointsForWindowBrightness>',
                b'        <Point>255,225</Point>\n    </BrightnessMappingPointsForWindowBrightness>', 1)),
            ('窗口亮度中间点偏移', patched.replace(b'<Point>64,64</Point>', b'<Point>64,60</Point>', 1)),
            ('曲线仅2点', re.sub(
                rb'<DayModeBrightnessPoints>.*?</DayModeBrightnessPoints>',
                b'<DayModeBrightnessPoints>\n'
                b'        <Point>0,14</Point>\n'
                b'        <Point>70000,255</Point>\n'
                b'    </DayModeBrightnessPoints>', patched, count=1, flags=re.S)),
            ('曲线100点越界', re.sub(
                rb'<DayModeBrightnessPoints>.*?</DayModeBrightnessPoints>',
                b'<DayModeBrightnessPoints>\n'
                + b''.join(f'        <Point>{i * 700},{min(255, 14 + i * 2)}</Point>\n'.encode() for i in range(99))
                + b'        <Point>70000,255</Point>\n'
                b'    </DayModeBrightnessPoints>', patched, count=1, flags=re.S)),
        ]
        for label, payload in bad_cases:
            with self.subTest(case=label), self.assertRaises(ValueError):
                brt.validate_labc_xml(payload)
