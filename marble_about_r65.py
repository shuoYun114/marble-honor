"""r65 Settings overlay with the stock Honor tools already present in data276."""
from hashlib import sha256
import marble_about_r64 as base
from marble_about_r64 import OLD, previous, EXTRA
import marble_r65 as r

PATH = 'overlay/MarblePortAboutR65.apk'
APK = r.ASSETS / PATH
TARGET = '0141f09d598524225e5b728e8b7f5e9dc3fc6e49c72e901674943fb2d30c78a0'
TOOLS = base.TOOLS + (
    ('interpret', '面对面翻译', 'system/app/HnMagicTranslate', 'com.hihonor.magictranslate',
     'com.hihonor.magictranslate.facetoface.ui.activity.FaceToFaceMainActivity', 'android.intent.action.MAIN'),
    ('mirror', '镜子', 'system/priv-app/HnMirror', 'com.hihonor.mirror',
     'com.hihonor.mirror.Mirror', 'android.intent.action.MAIN'),
    ('quicknote', '速记', 'system/priv-app/HnNotePad', 'com.hihonor.notepad',
     'com.hihonor.notes.quicknote.QuickNoteActivity', 'android.intent.action.MAIN'),
    ('super_device', '荣耀互联', 'system/priv-app/DeviceControlCenter', 'com.hihonor.controlcenter',
     'com.hihonor.controlcenter.settings.SuperDeviceSettingsActivity', EXTRA),
    ('share_input', '键鼠共享', 'system/app/HnVirtualInput', 'com.hihonor.virtualinput',
     'com.hihonor.moduleBusiness.inputshare.HnInputShareActivity', EXTRA),
    ('share_display', '屏幕共享', 'system/priv-app/HnPCAssistant', 'com.hihonor.pcassistant',
     'com.hihonor.pcassistant.ScreenShareSettingsActivityAlias', EXTRA),
    ('cast', '无线投屏', 'system/priv-app/Settings', 'com.android.settings',
     'com.android.settings.Settings$WifiDisplaySettingsActivity', 'android.settings.CAST_SETTINGS'),
    ('display_sink', '无线显示器', 'system/priv-app/HnPCAssistant', 'com.hihonor.pcassistant',
     'com.hihonor.associateassistant.WFDSettingsActivityAlias', EXTRA),
)


def verify(apk):
    if sha256(apk.read_bytes()).hexdigest() != TARGET:
        raise ValueError('Unexpected r65 Settings overlay')
    base.verify(apk, 65, TOOLS)


def check_targets(system):
    base.check_targets(system, TOOLS)


if __name__ == '__main__':
    if APK.exists():
        verify(APK)
        print(sha256(APK.read_bytes()).hexdigest())
    else:
        base.build(APK, 65, TOOLS)
