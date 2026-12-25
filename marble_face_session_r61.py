"""在锁定的服务主 DEX 上修补人脸会话关闭、创建和调度失败路径。"""
from functools import lru_cache
from pathlib import Path
import re
import subprocess
from tempfile import TemporaryDirectory

from marble_freezer_commit import JADX
from marble_freezer_serial import COMMON
from stage_r45_system import _check_source

HERE = Path(__file__).resolve().parent / 'face-session-r61'
SENSORS = 'com/android/server/biometrics/sensors/'
FACE = SENSORS + 'face/aidl/'
SWITCH = SENSORS + 'BiometricScheduler$UserSwitchClientCallback'
CLIENTS = ('StartUser', 'StopUser', 'RevokeChallenge', 'GenerateChallenge',
           'Removal', 'Authentication', 'Enroll')
TARGET = 'a4cd2dbb92a7387b6f4d84f848e190094dd2954f4efe0f309be10e1a7ff15d4a'
SOURCE = '20f57137c93d81c88d947eb936eacc87aaec5ee0e19a1fb23cf65c33786e1e19'


def expand(source):
    return re.sub(r'L([A-Za-z][\w$]*);',
                  lambda m: 'L' + (SENSORS if m[1].startswith(('BiometricScheduler', 'StopUserClient',
                                                              'BaseClientMonitor')) else FACE) + m[1] + ';',
                  source)


def replace(text, old, new):
    if text.count(old) != 1:
        raise ValueError(f'人脸补丁位点不唯一 {old}')
    return text.replace(old, new)


def edit(smali, omit=None):
    for client in CLIENTS:
        name = FACE + 'Face' + client + 'Client'
        if omit == ('start' if client == 'StartUser' else 'clients'):
            continue
        path = smali / (name + '.smali')
        source = path.read_text()
        expected = 4 if client in ('Enroll', 'Authentication') else 1
        changed = 0

        def guard(match):
            nonlocal changed
            method = match[0]
            # 只处理 HAL 操作，保留给上层监听器发送通知的异常行为。
            if not any(call in method for call in ('ISession;->', 'ICancellationSignal;->',
                                                   '->doEnroll(', '->doAuthenticate(', 'IFace;->')):
                return method
            remote = re.search(r'^    \.catch Landroid/os/RemoteException; (.*)$', method, re.M)
            if remote is None:
                return method
            changed += 1
            method = replace(method, remote[0], remote[0] + '\n    .catch Ljava/lang/RuntimeException; ' + remote[1])
            method = re.sub(r'(invoke-static \{[vp]\d+, [vp]\d+), [vp]\d+(\}, Landroid/util/Slog;->\w+\(Ljava/lang/String;Ljava/lang/String;)Ljava/lang/Throwable;(\)I)',
                            r'\1\2\3', method)
            return method

        source = re.sub(r'^\.method .*?^\.end method', guard, source, flags=re.M | re.S)
        if changed != expected:
            raise ValueError(f'{name} 保护区数量不符 {changed}')
        if client == 'StartUser':
            source = replace(source, '    #@b\n    .line 63', '    :null_session\n    #@b\n    .line 63')
            source = replace(source, '    #@2c\n    .line 70',
                             '    if-eqz v2, :null_session\n\n    #@2c\n    .line 70')
            source = source.replace('"HAL instance is null, unable to start user"', '"Face session: HAL or session is null"')
            source = source.replace('"Remote exception"', '"Face session: HAL create failed"')
            # 将 Binder 异常区间截在调用系统回调之前，避免回调失败导致二次完成。
            catch = re.search(r'    :try_end_44\n(?:    \.catch [^\n]+\n){2}', source)[0]
            source = replace(source, catch, '')
            source = replace(source, '    #@33\n    .line 71', catch + '\n    #@33\n    .line 71')
            source = replace(source, '    :null_session\n', '    :null_session\n    :try_end_early\n')
            source = replace(source, '    :cond_1a\n', '    :cond_1a\n    :try_start_hal\n')
            source = source.replace('{:try_start_3 .. :try_end_44}', '{:try_start_hal .. :try_end_44}')
            source = replace(source, '    :try_end_early\n', '    :try_end_early\n' + catch.replace(
                '    :try_end_44\n', '').replace(':try_start_3 .. :try_end_44', ':try_start_3 .. :try_end_early'))
        path.write_text(source)

    if omit != 'close':
        path = smali / (FACE + 'Sensor$1$1.smali')
        source = path.read_text()
        declaration = '.implements Ljava/lang/Runnable;'
        source = replace(source, '# interfaces', '# interfaces\n' + declaration)
        source, count = re.subn(r'^\.method public onHardwareUnavailable\(\)V.*?^\.end method\n',
                                expand((HERE / 'SensorCallback.smali').read_text()), source, flags=re.M | re.S)
        if count != 1:
            raise ValueError('人脸关闭入口不唯一')
        path.write_text(source)

        path = smali / (FACE + 'AidlResponseHandler.smali')
        source = replace(path.read_text(), '.method public onSessionClosed()V',
                         '.method private marbleOriginalSessionClosed()V')
        source, count = re.subn(r'^\.method private synthetic lambda\$onError\$4\(.*?^\.end method\n',
                                '', source, flags=re.M | re.S)
        if count != 1:
            raise ValueError('人脸硬件错误入口不唯一')
        path.write_text(source + '\n' + expand((HERE / 'ResponseHandler.smali').read_text()))

    if omit != 'queue':
        path = smali / (SWITCH + '.smali')
        source = replace(path.read_text(), '    #@4b\n    goto :goto_67',
                         '    #@4b\n    goto :marble_abort')
        source += '\n' + expand((HERE / 'SwitchCallback.smali').read_text())
        call = (f'    invoke-static {{v2, p1, p2}}, L{SWITCH};->marbleAbort('
                + expand('LBiometricScheduler;LBaseClientMonitor;Z)V'))
        # 失败通知在锁外执行，也不应落入原来的 monitor-exit 异常处理范围。
        source = replace(source, '    #@67\n', '    goto :goto_67\n\n    :marble_abort\n'
                         + call + '\n    goto :goto_67\n\n    #@67\n')
        path.write_text(source)


@lru_cache(maxsize=1)
def rewrite(data, omit=None):
    _check_source(data, SOURCE, 'r61 人脸会话原始主 DEX')
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, smali, selected, after = (root / p for p in ('before.dex', 'smali', 'selected.dex', 'after.dex'))
        before.write_bytes(data)
        subprocess.run(['javac', '-cp', JADX, '-d', root, *COMMON, HERE / 'SessionDex.java'], check=True)
        java = ['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'SessionDex']
        names = [SWITCH, FACE + 'Sensor$1$1', FACE + 'AidlResponseHandler',
                 *(FACE + 'Face' + name + 'Client' for name in CLIENTS)]
        subprocess.run([*java, 'read', before, smali, *(f'L{name};' for name in names)], check=True)
        edit(smali, omit)
        subprocess.run([*java, 'write', before, selected, smali, after,
                        'verify' if omit is None else 'variant'], check=True)
        subprocess.run(['dexdump', '-c', after], check=True, capture_output=True)
        result = after.read_bytes()
    if omit is None:
        _check_source(result, TARGET, 'r61 人脸会话主 DEX')
    return result
