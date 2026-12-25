"""Build r64's About Phone and System & updates overlay against the data276 Settings app."""
from hashlib import sha256
import os
from pathlib import Path
import re
import secrets
import subprocess
from tempfile import TemporaryDirectory

from build_about_overlay import PORT_INFO_PATH, PORT_MAP_PATH, tool
from build_r46_overlays import ABOUT, FRAMEWORK, PINS, SETTINGS, WORK, _compile
from marble_image import Image
from stage_r45_system import _check_source, _replace_once
import marble_about_r63 as previous
import marble_r64 as r

OLD = previous.PATH
PATH = 'overlay/MarblePortAboutR64.apk'
APK = r.ASSETS / PATH
TARGET = 'ab87c19507f3b95b23870e329cc437c926c319bf2be52c70224a9a50788b43be'
EXTRA = 'com.android.settings.action.EXTRA_APP_SETTINGS'
TOOLS = (
    ('float', '悬浮球', 'system/app/HnFloatTasks', 'com.hihonor.android.FloatTasks',
     'com.hihonor.android.FloatTasks.FloatTaskSettingsAlias', EXTRA),
    ('windows', '智慧多窗', 'system/app/HnDockBar', 'com.hihonor.hndockbar',
     'com.hihonor.hndockbar.settings.MultiWinSettingsForSettings', EXTRA),
    ('portal', '任意门', 'system/priv-app/HnMagicPortal', 'com.hihonor.hnmagicportal',
     'com.hihonor.hnmagicportal.AnyDoorActivityAlias', EXTRA),
    ('record', '屏幕录制', 'system/priv-app/HnScreenRecorder', 'com.hihonor.screenrecorder',
     'com.hihonor.screenrecorder.activities.SettingActivity', EXTRA),
    ('share', '荣耀分享', 'system/app/HonorShare', 'com.hihonor.android.instantshare',
     'com.hihonor.android.instantshare.SettingsActivitySettingsEntryAlias', EXTRA),
    ('tap', '一碰分享', 'system/app/HonorShare', 'com.hihonor.android.instantshare',
     'com.hihonor.android.onetouchshare.OneTouchSettingsActivitySettingsEntryAlias', EXTRA),
    ('game', '游戏空间', 'system/priv-app/GameAssistant', 'com.hihonor.gameassistant',
     'com.hihonor.gameassistant.gamespace.GameSpaceActivity', ''),
    ('remote', '智能遥控', 'product_h/app/HnRemoteController', 'com.hihonor.android.remotecontroller',
     'com.hihonor.android.remotecontroller.app.RemoteControllerActivity', 'android.intent.action.MAIN'),
)


def check_targets(system, tools=TOOLS):
    with TemporaryDirectory() as tmp:
        settings = Path(tmp) / 'Settings.apk'
        settings.write_bytes(system.dump(SETTINGS))
        _check_source(settings.read_bytes(), PINS[SETTINGS], SETTINGS)
        document = tool('aapt2', 'dump', 'xmltree', settings, '--file', 'AndroidManifest.xml')
        permission = 'com.hihonor.permission.external_app_settings.USE_COMPONENT'
        if ('sharedUserId(0x0101000b)="android.uid.system"' not in document or
                not re.search(r'E: permission .*\n\s+A: .*:name\(0x01010003\)="' + re.escape(permission) + '"', document)):
            raise ValueError('Missing Settings identity or external Settings permission')
        manifests = {}
        for key, title, directory, pkg, component, action in tools:
            if pkg not in manifests:
                name = Path(directory).name + '.apk'
                file = Path(tmp) / name
                file.write_bytes(system.dump(directory + '/' + name))
                manifests[pkg] = tool('aapt2', 'dump', 'xmltree', file, '--file', 'AndroidManifest.xml')
            manifest = manifests[pkg]
            if f'A: package="{pkg}"' not in manifest:
                raise ValueError(pkg)
            application = manifest.split('E: application ', 1)[1].split('E: ', 1)[0]
            if ':enabled(0x0101000e)=false' in application or ':permission(' in application:
                raise ValueError('Unexpected application defaults ' + pkg)
            activities = re.split(r'\n\s+E: (?=activity(?:-alias)? )', manifest)
            matches = []
            for block in activities:
                if not block.startswith(('activity ', 'activity-alias ')):
                    continue
                attrs = block.split('E: ')[0]
                if f':name(0x01010003)="{component}"' not in attrs or ':exported(0x01010010)=true' not in attrs:
                    continue
                if ':enabled(0x0101000e)=false' in attrs or action and f'="{action}"' not in block:
                    continue
                if ':permission(' in attrs and f'="{permission}"' not in attrs:
                    raise ValueError('Unexpected permission ' + component)
                matches.append(block)
            if len(matches) != 1:
                raise ValueError('Missing or ambiguous entry ' + title)
            # Screen Recorder exposes an alias with the same name as its private activity.
            if matches[0].startswith('activity-alias '):
                target = re.search(r':targetActivity\(0x01010202\)="([^"]+)"', matches[0])[1]
                if not any(block.startswith('activity ') and f':name(0x01010003)="{target}"' in block.split('E: ')[0]
                           and ':enabled(0x0101000e)=false' not in block.split('E: ')[0] for block in activities):
                    raise ValueError('Missing alias target ' + target)


def verify(apk, version=64, tools=TOOLS):
    subprocess.run(['zipalign','-c','4',apk],check=True)
    subprocess.run(['apksigner','verify',apk],check=True)
    _check_source(previous.APK.read_bytes(),previous.TARGET,OLD)
    for xml in ('AndroidManifest.xml', PORT_INFO_PATH, PORT_MAP_PATH, previous.DASH):
        old = tool('aapt2','dump','xmltree',previous.APK,'--file',xml)
        new = tool('aapt2','dump','xmltree',apk,'--file',xml)
        if xml == 'AndroidManifest.xml':
            old = old.replace('local.marble.port.about.r63',f'local.marble.port.about.r{version}').replace('priority(0x0101001c)=630',f'priority(0x0101001c)={version}0')
        elif xml == PORT_INFO_PATH:
            field = 'summary(0x010101e9)="r63" (Raw: "r63")'
            if old.count(field) != 1:
                raise ValueError('Version field missing')
            old = old.replace(field,field.replace('r63',f'r{version}'))
        elif xml == previous.DASH:
            attrs = lambda line: re.sub(r' \(line=\d+\)$','',line,flags=re.M)
            old = attrs(old)
            new = attrs(new)
            if not new.startswith(old):
                raise ValueError('Original dashboard changed')
            tail = new[len(old):]
            fields = re.findall(r':(title|key|targetPackage|action|targetClass)\(0x\w+\)="([^"]+)"',tail)
            expect = [('title','荣耀工具'),('key','marble_honor_tools')]
            for key, title, _, pkg, component, action in tools:
                expect.extend([('title',title),('key','marble_'+key),('targetPackage',pkg)])
                if action:
                    expect.append(('action',action))
                expect.append(('targetClass',component))
            if fields != expect or tail.count('E: intent') != len(tools) or tail.count('E: com.hihonor.settingslib.preference.ArrowPreference') != len(tools):
                raise ValueError('Unexpected tools ' + repr(fields))
            continue
        if old != new:
            raise ValueError('Unexpected overlay change ' + xml)


def build(apk=APK, version=64, tools=TOOLS):
    base = Image(r.BASE)
    check_targets(base, tools)
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        (root/'res/xml').mkdir(parents=True)
        for path, pin in ABOUT.items():
            data = (WORK/'r45/about'/path).read_bytes()
            _check_source(data,pin,path)
            if path == 'AndroidManifest.xml':
                data = _replace_once(data,b'.about.r45"',f'.about.r{version}"'.encode(),path)
                data = _replace_once(data,b'priority="550"',f'priority="{version}0"'.encode(),path)
            elif path == PORT_INFO_PATH:
                data = _replace_once(data,b'android:summary="r45"',f'android:summary="r{version}"'.encode(),path)
            elif path == PORT_MAP_PATH:
                data = _replace_once(data,b'</overlay>',previous.DASH_ITEM.encode()+b'</overlay>',path)
            (root/path).write_bytes(data)
        dash = (previous.APK.parent.parent/Path(previous.DASH).name).read_text()
        group = '  <com.hihonor.settingslib.preference.HwPreferenceCategory android:key="marble_honor_tools" android:title="荣耀工具">\n'
        for key, title, _, pkg, component, action in tools:
            act = f' android:action="{action}"' if action else ''
            group += f'''    <com.hihonor.settingslib.preference.ArrowPreference android:key="marble_{key}" android:title="{title}">
      <intent{act} android:targetPackage="{pkg}" android:targetClass="{component}" />
    </com.hihonor.settingslib.preference.ArrowPreference>
'''
        group += '  </com.hihonor.settingslib.preference.HwPreferenceCategory>\n'
        (root/previous.DASH).write_text(dash.replace('</PreferenceScreen>',group+'</PreferenceScreen>'))
        for path in (FRAMEWORK,SETTINGS):
            data = base.dump(path)
            _check_source(data,PINS[path],path)
            (root/Path(path).name).write_bytes(data)
        raw, aligned, signed, key = (root/p for p in ('raw.apk','aligned.apk',apk.name,'trial.p12'))
        _compile(root,root/'framework-res.apk',raw,'-I',root/'Settings.apk','--package-id','0x80',
                 '--compile-sdk-version-code','36','--compile-sdk-version-name','16')
        subprocess.run(['zipalign','4',raw,aligned],check=True)
        env = dict(os.environ,RRO_TRIAL=secrets.token_urlsafe(34))
        subprocess.run(['keytool','-genkeypair','-keyalg','RSA','-keysize','3072','-validity','10000',
                        '-dname',f'CN=Marble About r{version}','-alias',f'about-r{version}','-keystore',key,
                        '-storepass:env','RRO_TRIAL','-noprompt'],env=env,check=True)
        subprocess.run(['apksigner','sign','--ks',key,'--ks-pass','env:RRO_TRIAL',
                        '--v1-signing-enabled','false','--v4-signing-enabled','false','--out',signed,aligned],
                       stdin=subprocess.DEVNULL,env=env,check=True)
        verify(signed, version, tools)
        apk.parent.mkdir(parents=True,exist_ok=True)
        with apk.open('xb') as out:
            out.write(signed.read_bytes())
        print(sha256(apk.read_bytes()).hexdigest())


if __name__ == '__main__':
    if APK.exists():
        _check_source(APK.read_bytes(),TARGET,PATH)
        verify(APK)
    else:
        build()
