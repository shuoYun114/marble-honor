"""r55 之后合并双击串行下发、开机补读、刷新率写入和插拔线重试。"""
from preflight_touch_sync import IMAGE, bounds, gesture, read, stage_system, check_payloads
import preflight_touch_sync as candidate

RELEASE = 'r56-touch'


def system_plan(release=RELEASE):
    if release != RELEASE:
        raise ValueError(f'不支持的组合 {release}')
    return candidate.system_plan()
