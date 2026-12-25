"""Validate the complete, independently signed Xiaomi OMAPI package and its host."""
from hashlib import sha256
from pathlib import Path
import subprocess
import xml.etree.ElementTree as ET

from marble_image import Image
from marble_wallet_r63 import TSM, XIAOMI, FILES

APK = Path(__file__).resolve().parent / 'marble-wallet-r63/XiaomiSecureElement.apk'
DIR = 'system/app/SmartcardService'
SERVICE = DIR + '/SmartcardService.apk'
HONOR = 'd638c59f41f565c10075750df8b2d9330b3fd50f3c9650bbd06d4bb293d56ccb'
XIAOMI_SE = '36ffa0680e49f6b10d18b7a5ff88456ff87b6a3403a104fa0d5023c472acaa00'
STALE = {SERVICE + '.prof', DIR + '/oat', DIR + '/oat/arm64',
         DIR + '/oat/arm64/SmartcardService.odex', DIR + '/oat/arm64/SmartcardService.vdex'}


def check_host(archive):
    system = Image(archive)
    if sha256(system.dump(TSM)).hexdigest() != FILES['system'][TSM][1]:
        raise ValueError('Unrecognized TSM')
    odm = Image(archive, 'odm')
    manifest = ET.fromstring(odm.dump('etc/vintf/manifest_marble.xml'))
    instances = {h.text for hal in manifest.findall('hal') if hal.findtext('name') == 'android.hardware.secure_element'
                 for h in hal.findall('fqname')}
    if not {'@1.2::ISecureElement/' + n for n in ('eSE1', 'SIM1', 'SIM2')} <= instances:
        raise ValueError('Missing marble Secure Element HAL')
    for slot in ('ese', 'uicc'):
        name = 'android.hardware.se.omapi.' + slot
        xml = ET.fromstring(odm.dump('etc/permissions/sku_marble/' + name + '.xml'))
        if name not in {e.get('name') for e in xml.findall('feature')}:
            raise ValueError(name)
    policy = ET.fromstring(Image(archive, 'vendor').dump('etc/selinux/vendor_mac_permissions.xml'))
    if not any(s.find('seinfo[@value="platform"]') is not None and
               sha256(bytes.fromhex(s.get('signature', ''))).hexdigest() == XIAOMI for s in policy.findall('signer')):
        raise ValueError('Missing factory signer mapping')
    if sha256(APK.read_bytes()).hexdigest() != XIAOMI_SE:
        raise ValueError('Xiaomi original differs')
    cert = subprocess.check_output(['apksigner', 'verify', '--print-certs', APK], text=True)
    if 'certificate SHA-256 digest: ' + XIAOMI not in cert:
        raise ValueError('Unexpected SE signing certificate')


def identify(system):
    pin = sha256(system.dump(SERVICE)).hexdigest()
    if pin == HONOR:
        return 'r63-marble-perf276'
    if pin != XIAOMI_SE or system.children(DIR) != {'.', '..', 'SmartcardService.apk'}:
        raise ValueError('Unexpected OMAPI service or stale precompiled files')
    return 'r63-marble-mi-se276'
