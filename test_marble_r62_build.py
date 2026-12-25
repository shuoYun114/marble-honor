"""从原件核验静态覆盖包、四分区计划、含文件名的类型转换及成品拒绝路径。"""
from copy import deepcopy
from hashlib import sha256
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

import build_marble_r62 as build
from build_r46_overlays import SYSTEMUI
from marble_image import Image
import marble_about_r62 as about
import test_marble_r61_vendor as cil


class BuildTests(TestCase):
    def test_about_signed_and_mapped(self):
        self.assertEqual(sha256(about.payload()).hexdigest(),
                         '465c86afba93da33c0b6a8eaadb90967d35224b4f520db499d006a2f1583f537')
        manifest = about.tool('aapt2', 'dump', 'xmltree', about.APK, '--file', 'AndroidManifest.xml')
        for value in ('local.marble.port.about.r62', 'com.android.settings', 'priority(0x0101001c)=620',
                      'isStatic(0x0101055a)=true', 'resourcesMap('):
            self.assertIn(value, manifest)
        xml = about.tool('aapt2', 'dump', 'xmltree', about.APK, '--file', about.PORT_INFO_PATH)
        self.assertEqual(xml.count('summary(0x010101e9)="r62"'), 1)
        self.assertEqual(xml.count('key(0x010101e8)="marble_port_version"'), 1)
        self.assertNotIn('"r45"', xml)

    def test_original_about_is_rejected(self):
        with TemporaryDirectory() as tmp:
            original = Path(tmp) / 'r45.apk'
            original.write_bytes(Image(build.BASE, 'product').dump(about.OLD))
            with self.assertRaisesRegex(ValueError, '覆盖包节点不符'):
                about.verify(original)

    def test_product_inherits_original_attributes(self):
        base = {k: (1, 2, 3, k, 4) for k in (about.OLD, build.r61.SYSUI_R42_PATH,
                                            *build.r61.brightness.DISPLAY_TARGETS)}
        expected = build.expectation(base, 'product')
        self.assertEqual(expected[about.OLD], base[about.OLD])
        self.assertEqual(expected[about.PATH], (1, 2, 3, about.TARGET, 4))
        self.assertEqual(expected.keys() - base.keys(), {about.PATH, build.r61.POSITION})
        self.assertEqual(build.PLAN['product'][1:], (191, 193))

    def test_retained_changes_and_apks(self):
        for part in build.PLAN:
            old = getattr(build.r61, part.upper())
            changes = build.PLAN[part][0]
            changed = {key for key in changes if old.get(key) != changes[key]}
            self.assertEqual(changed, {'system': set(build.framework.TARGETS) | {build.clock.PATH},
                                       'product': {about.PATH}}.get(part, set()))
            self.assertLessEqual(old.keys(), changes.keys())
        manager = 'system/priv-app/HnSystemManager/HnSystemManager.apk'
        for path, pin in {SYSTEMUI: about.PINS[SYSTEMUI], about.SETTINGS: about.PINS[about.SETTINGS],
                          manager: '4763152308a8920a1ac6a258a6aa74ce05aef296bb01ee7b664fa35b8eecd0cf'}.items():
            self.assertNotIn(path, build.SYSTEM)
            for base in (build.BASE, build.r61.OUT):
                self.assertEqual(sha256(Image(base).dump(path)).hexdigest(), pin)

    def test_typetransition_with_and_without_filename(self):
        for revised in (False, True):
            rows = cil.baseline(revised)
            if revised:
                rows = rows + [('新增', i, e) for i, e in enumerate(cil.parse_sexp(cil.vendor.ADDITION))]
            _, values = cil.expand(rows)
            rules = [e for _, _, e in rows if e[0] == 'typetransition']
            self.assertEqual(len(rules), 1036 if revised else 1033)
            self.assertEqual(sum(len(e) == 6 for e in rules), 215)
            targets = {}
            for _, src, dst, cls, *suffix in rules:
                for s in cil.bits(values[src]):
                    for d in cil.bits(values[dst]):
                        key = s, d, cls, *suffix[:-1]
                        out = values[suffix[-1]]
                        self.assertEqual(targets.setdefault(key, out), out, key)

    def test_verify_rejects_incomplete_or_wrong_readback(self):
        report = {k: dict(changes=changes, base_paths=n, mounted_paths=m, bytes=1, sha256='a' * 64,
                          removed=sorted(build.r61.fan.REMOVED) if k == 'system' else [])
                  for k, (changes, n, m) in build.PLAN.items()}
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for part, key, value in (('system', 'changes', build.r61.SYSTEM), ('product', 'changes', build.r61.PRODUCT),
                                     ('system', 'removed', []), ('product', 'mounted_paths', 192),
                                     ('vendor', 'sha256', 'g' * 64), ('system_ext', 'bytes', 0)):
                bad = deepcopy(report)
                bad[part][key] = value
                (root / 'mounted-readback.json').write_text(json.dumps(bad))
                with self.assertRaisesRegex(ValueError, part):
                    build.verify(root)
            (root / 'mounted-readback.json').write_text('{}')
            with self.assertRaisesRegex(ValueError, '分区集合'):
                build.verify(root)
