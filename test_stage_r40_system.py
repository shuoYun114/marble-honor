"""r40 系统分区修复单元测试：AGP 低亮度限频、560 DPI 残留、默认圆角图标包与切频脚本。"""

from hashlib import sha256
from io import BytesIO
from pathlib import Path
import subprocess
import tarfile
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch
from xml.etree import ElementTree as ET
from zipfile import ZipFile

import stage_r40_system as r40s


def _sample_agp() -> bytes:
    return b'''<?xml version="1.0" encoding="utf-8"?>
<Config>
<Params name="dynamic_fps_config" value="1">
<Param name="custom_ploy">
<Ploy  name ="4" isDynamic="0" lightLimit="0" min="120" max="120"/>
<Ploy  name ="40" isDynamic="1" lightLimit="1" min="60" max="90"/>
<Ploy  name ="41" isDynamic="1" lightLimit="1" min="60" max="120"/>
<Ploy  name ="46" isDynamic="1" lightLimit="1" min="60" max="90"/>
</Param>
    <Param name="support_screen_mode_change_switch" value="2" ploy_name="4">
      <screen_mode name="normal_screen" base_rate="0"/>
    </Param>
    <Param name="screen_light_config" value="2">
        <light_option freq = "60" from = "120"/>
    </Param>
</Params>
</Config>
'''


def _sample_hwt(with_masks: bool = True) -> bytes:
    icons_buf = BytesIO()
    with ZipFile(icons_buf, 'w') as iz:
        if with_masks:
            iz.writestr('icon_masks/default.png', b'PNGDATA')
            iz.writestr('icon_masks/icons_config.xml', b'<HnTheme/>')
        else:
            iz.writestr('other.txt', b'nope')
    hwt_buf = BytesIO()
    with ZipFile(hwt_buf, 'w') as hz:
        hz.writestr('icons', icons_buf.getvalue())
    return hwt_buf.getvalue()


class StageR40SystemTests(unittest.TestCase):
    def test_patch_agp_light_limit_disables_all_light_limits(self):
        sample = _sample_agp()
        with patch.object(r40s, 'AGP_SHA256', sha256(sample).hexdigest()):
            out = r40s.patch_agp_light_limit(sample)
        root = ET.fromstring(out)
        for ploy in root.findall('.//Ploy'):
            self.assertEqual(ploy.get('lightLimit'), '0')
        self.assertEqual(root.find('.//Param[@name="screen_light_config"]').get('value'), '0')
        self.assertEqual(root.find('.//Param[@name="support_screen_mode_change_switch"]').get('value'), '0')

    def test_patch_agp_rejects_wrong_digest(self):
        with self.assertRaises(ValueError):
            r40s.patch_agp_light_limit(_sample_agp())

    def test_patch_product_h_density_replaces_both_560_entries(self):
        sample = b'ro.config.app_big_icon_size=210\nro.sf.lcd_density=560\nro.sf.real_lcd_density=560\n'
        with patch.object(r40s, 'LOCAL_PROP_SHA256', sha256(sample).hexdigest()):
            out = r40s.patch_product_h_density(sample)
        self.assertIn(b'ro.sf.lcd_density=380\n', out)
        self.assertIn(b'ro.sf.real_lcd_density=380\n', out)
        self.assertNotIn(b'560', out)

    def test_extract_default_theme_icons_validates_masks(self):
        icons = r40s.extract_default_theme_icons(_sample_hwt(with_masks=True))
        self.assertGreater(len(icons), 0)
        with self.assertRaises(ValueError):
            r40s.extract_default_theme_icons(_sample_hwt(with_masks=False))

    def test_refresh_script_syntax_and_rc_guards_user_themes(self):
        chk = subprocess.run(['sh', '-n'], input=r40s.REFRESH_SYNC_SCRIPT, capture_output=True)
        self.assertEqual(chk.returncode, 0, chk.stderr.decode(errors='replace'))
        rc = r40s.REFRESH_SYNC_RC.decode('utf-8')
        # 必须确保在 persist 属性加载后检查，且用户已启用主题时不覆写
        self.assertIn('on load_persist_props_action', rc)
        self.assertIn('property:persist.sys.marble.default_icons_seeded=', rc)
        self.assertIn('property:persist.sys.usingtheme=', rc)
        self.assertIn('seclabel u:r:shell:s0', rc)

    def test_stage_system_tar_adds_expected_entries_and_xattrs(self):
        agp = _sample_agp()
        prop = b'ro.sf.lcd_density=560\nro.sf.real_lcd_density=560\n'
        icons = r40s.extract_default_theme_icons(_sample_hwt(with_masks=True))
        with TemporaryDirectory() as tmp:
            src = Path(tmp) / 'src.tar'
            dst = Path(tmp) / 'dst.tar'
            with tarfile.open(src, 'w', format=tarfile.PAX_FORMAT) as arc:
                for name, data in ((r40s.AGP_PATH, agp), (r40s.LOCAL_PROP_PATH, prop)):
                    info = tarfile.TarInfo('./' + name)
                    info.size = len(data)
                    info.mode = 0o644
                    info.pax_headers = {'SCHILY.xattr.security.selinux': r40s.SYSTEM_LABEL}
                    arc.addfile(info, BytesIO(data))
            with patch.object(r40s, 'AGP_SHA256', sha256(agp).hexdigest()), \
                 patch.object(r40s, 'LOCAL_PROP_SHA256', sha256(prop).hexdigest()):
                r40s.stage_system(src, dst, icons)
            with tarfile.open(dst, 'r') as out_arc:
                members = {m.name.removeprefix('./'): m for m in out_arc.getmembers()}
                self.assertIn(r40s.DEFAULT_THEME_DIR, members)
                self.assertEqual(members[r40s.REFRESH_SCRIPT_PATH].mode, 0o755)
                self.assertEqual(members[r40s.REFRESH_SCRIPT_PATH].gid, 2000)
                self.assertEqual(members[r40s.REFRESH_RC_PATH].mode, 0o644)
                self.assertEqual(
                    members[r40s.DEFAULT_ICONS_PATH].pax_headers.get('SCHILY.xattr.security.selinux'),
                    r40s.SYSTEM_LABEL,
                )


if __name__ == '__main__':
    unittest.main()
