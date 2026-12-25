import json
from hashlib import sha256
import unittest
from xml.etree import ElementTree
from zipfile import ZipFile
from io import BytesIO
from pathlib import Path

from build_marble_r63_gallery import PINS, XML
from marble_image import Image
from marble_r65 import BASE, OUT, NAME


class GalleryImage(unittest.TestCase):
    def test_scope(self):
        root = Path(__file__).resolve().parent
        record = json.loads((root / 'marble-r64/fixtures/gallery276-readback.json').read_text())
        added = record['added']
        self.assertEqual(len(added), 67)
        for path in added:
            self.assertTrue(path.startswith(('priv-app/MiuiGallery/', 'app/MiMediaEditor/'))
                            or path in ('priv-app/MiuiGallery', 'app/MiMediaEditor', 'etc/permissions/' + XML.name), path)
        current = json.loads((OUT / 'r65-readback.json').read_text())
        self.assertEqual(record['partitions']['system_ext_a']['sha256'], current['system_ext_a']['sha256'])
        # Both published directories were checked against the original ZIPs.
        # Keep checking all four unchanged entries after the ZIPs are retired.
        before, after = [
            json.loads((root / 'linux-dsu' / name /
                        f'Marble_MagicOS11_DSU-{name}-trial.verification.json').read_text())['entries']
            for name in ('r63-marble', 'r63-share-gallery')]
        self.assertEqual(set(before), {'system.img', 'product.img', 'vendor.img', 'odm.img', 'system_ext.img'})
        for name in before:
            if name != 'system_ext.img':
                self.assertEqual(after[name]['crc32'], before[name]['crc32'])
                self.assertEqual(after[name], before[name])
        self.assertEqual(after['system_ext.img']['sha256'], current['system_ext_a']['sha256'])

    def test_apk_and_libs(self):
        ext = Image(OUT / NAME, 'system_ext')
        for path, count in zip(PINS, (17, 41)):
            data = ext.dump(path)
            self.assertEqual(sha256(data).hexdigest(), PINS[path])
            with ZipFile(BytesIO(data)) as apk:
                members = [k for k in apk.namelist() if k.startswith('lib/arm64-v8a/') and k.endswith('.so')]
                self.assertEqual(len(members), count)
                for member in members:
                    remote = path.rsplit('/', 1)[0] + '/lib/arm64/' + member.split('/')[-1]
                    self.assertEqual(sha256(ext.dump(remote)).digest(), sha256(apk.read(member)).digest())

    def test_permissions_and_account(self):
        ext = Image(OUT / NAME, 'system_ext')
        system = Image(OUT / NAME)
        source_ext = Image(BASE, 'system_ext')
        source_system = Image(BASE)
        xml = ext.dump('etc/permissions/' + XML.name)
        self.assertEqual(xml, XML.read_bytes())
        grants = ElementTree.fromstring(xml).findall('privapp-permissions/permission')
        self.assertEqual([e.get('name') for e in grants], ['com.miui.mediaeditor.api.PROVIDER'])
        for p, pin in (
            ('etc/permissions/miui-libraries.xml', 'f24eec8043bac923b3450e516698143218d436d11b0475c8cd0c758b6362b84b'),
            ('priv-app/RtMiCloudSDK/RtMiCloudSDK.apk', 'e45a698ec842bdc27bc62041141638d15ad20b599d17c43001fcc16b7d9336fd'),
        ):
            self.assertEqual(ext.dump(p), source_ext.dump(p))
            self.assertEqual(sha256(ext.dump(p)).hexdigest(), pin)
        path = 'system/app/MIUIXiaomiAccount/MIUIXiaomiAccount.apk'
        self.assertEqual(system.dump(path), source_system.dump(path))
        self.assertEqual(sha256(system.dump(path)).hexdigest(),
                         'aa8e16d710097e7e513433c7ba37191d09e454b5fe26d6a3721d3c906343609e')
