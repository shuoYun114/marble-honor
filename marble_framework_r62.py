"""在锁定的 r61 服务和 r59 核心框架主 DEX 上定点修改，并生成配套校验树。"""
from hashlib import sha1
from pathlib import Path
from struct import pack_into
from zlib import adler32
import subprocess
from tempfile import TemporaryDirectory

from marble_face_session_r61 import COMMON, FACE, HERE, JADX, SENSORS, replace
import marble_services_r61 as services
from marble_phone_metadata import _policies
from r46_jar import replace_stored_dex
from r47_sim import metadata
from stage_r45_system import _check_source

FRAMEWORK = 'system/framework/framework.jar'
PROVIDER = FACE + 'FaceProvider'
HONOR_CALLBACK = PROVIDER + '$1'
SCHEDULER = SENSORS + 'BiometricScheduler'
WRAPPER = FACE.removesuffix('aidl/') + 'FaceService$FaceServiceWrapper'
CLIENT = 'android/content/ContentProviderClient'
INPUTS = {
    services.SERVICES: (services.SERVICES_TARGET, (PROVIDER, HONOR_CALLBACK, WRAPPER, SCHEDULER)),
    FRAMEWORK: ('5aeda255e6f0b0f37e38437cda95f3a1cbcc6c762fed780a6929671707e68efe', (CLIENT,)),
}
TARGETS = {
    services.SERVICES: '814a07b5cfc04f86db9741174b7e8a7ff12daa8d75e289892ed5a17a41937633',
    services.SERVICES_TREE: '9f3b420f892cd274b75a8d3b1b42ca8ec2d93b69549dc10bdfc2a7e5b6f29b52',
    FRAMEWORK: '1c1fc25fcab6b8441cffb6fed05dea4624e941444ff54f55b07399149c0f3b35',
    FRAMEWORK + '.fsv_meta': 'bc661be3a2e26d68a6c7250b25168ab87eb5c9b3d499ec2e1651dabe64fb7920',
}


def edit(name, source):
    if name == SCHEDULER:
        # 历史记录不能代替本次失效回调。每次都将原客户端交给双参数入口。
        start = source.index(f'.method public scheduleClientMonitor(L{SENSORS}BaseClientMonitor;)V')
        end = source.index('.end method', start)
        body = source[start:end]
        first = body.index(f'    instance-of v0, p1, L{SENSORS}InvalidationClient;')
        last = body.index('    const/4 v0, 0x0', body.index('->hasInvalidateAnthenticatorIds('))
        return source[:start] + body[:first] + body[last:] + source[end:]
    if name == WRAPPER:
        # 在原调用方身份下只判断一次锁屏权限和包名。归属不符时由系统抛出安全异常。
        start = source.index('    move-result v10\n', source.index('.method public authenticate('))
        end = source.index('    move-result v11\n', start) + len('    move-result v11\n')
        source = source[:start] + '''    move-result v10
    if-eqz v10, :marble_checked
    invoke-static {}, Landroid/os/Binder;->getCallingUid()I
    move-result v2
    # 此版系统对根进程（UID 0）豁免包归属检查，不能据此认定锁屏身份。
    if-nez v2, :marble_check_package
    const-wide/16 v2, -0x1
    return-wide v2
    :marble_check_package
    const-class v3, Landroid/app/AppOpsManager;
    invoke-virtual {v1, v3}, Landroid/content/Context;->getSystemService(Ljava/lang/Class;)Ljava/lang/Object;
    move-result-object v3
    check-cast v3, Landroid/app/AppOpsManager;
    invoke-virtual {v3, v2, v0}, Landroid/app/AppOpsManager;->checkPackage(ILjava/lang/String;)V
    :marble_checked
    move v11, v10
''' + source[end:]
        # 保留调用权限、跨用户检查和按传感器查找。使用已存在的按用户取模板分支。
        start = source.index('    :cond_47\n    if-eqz v1, :cond_57')
        end = source.index('    :cond_57\n    invoke-interface {p0, p1, p2}', start)
        return source[:start] + '    :cond_47\n' + source[end:]
    if name == HONOR_CALLBACK:
        # 终态先撤销取消路由，再转发原回调。采集进度不结束请求。
        for signature in ('onAuthenticationSucceeded()V', 'onAuthenticationFailed()V', 'onError(I)V'):
            start = source.index('.method public ' + signature)
            end = source.index('.end method', start)
            owner = f'    iget-object v0, p0, L{HONOR_CALLBACK};->this$0:L{PROVIDER};'
            pos = source.index(owner, start, end) + len(owner)
            source = source[:pos] + f'\n    invoke-virtual {{v0}}, L{PROVIDER};->clearHonorRequest()V' + source[pos:]
        return source
    if name == PROVIDER:
        # 由真实传感器回答硬件查询。绝不写入测试开关或替换 HAL。
        start = source.index('.method public isHardwareDetected(I)Z')
        body = source.index('    .line 615', start)
        end = source.index('    #@13', body)
        source = (source[:start] + '.method public isHardwareDetected(I)Z\n    .registers 3\n'
                  + source[body:end] + source[source.index('.end method', end):])
        # 原生客户端只接主用户、非加密、非预认证的锁屏请求。其余仍走原有分支。
        source = replace(source, '    if-eqz v3, :cond_84', '''    if-nez v3, :marble_session
    if-nez v0, :cond_84
    move-wide/from16 v4, p6
    const-wide/16 v6, 0x0
    cmp-long v3, v4, v6
    if-nez v3, :cond_84
    move/from16 v3, p9
    if-nez v3, :cond_84
    # 预认证入口固定 p8 为真。直连入口的 p11 已核对权限、锁屏包名和调用方归属。
    move/from16 v3, p8
    if-nez v3, :cond_84
    move/from16 v3, p11
    if-eqz v3, :cond_84
    :marble_session''')
        # 仅荣耀分支记录归属。模板查询可改写静态包名，取消时必须沿用发起时的包名。
        source = replace(source, '.field private mOperationId:J', '''.field private mOperationId:J
.field private mHonorRequestId:J
.field private mHonorPackage:Ljava/lang/String;
.field private volatile mHonorToken:Landroid/os/IBinder;''')
        # 此处 v6 是请求号，v9 是传给荣耀的操作号。服务缺失或提交失败都不保留活跃记录。
        start = source.index('    if-eqz v0, :cond_b7', source.index(' lambda$scheduleAuthenticate$12('))
        end = source.index('    :cond_b7\n', start) + len('    :cond_b7\n')
        source = source[:start] + f'''    if-eqz v0, :cond_b7
    sget-object v2, L{PROVIDER};->mOpPackageName:Ljava/lang/String;
    iput-object v2, v1, L{PROVIDER};->mHonorPackage:Ljava/lang/String;
    iput-wide v6, v1, L{PROVIDER};->mHonorRequestId:J
    move-object/from16 v3, p2
    iput-object v3, v1, L{PROVIDER};->mHonorToken:Landroid/os/IBinder;
    const/4 v3, 0x7
    invoke-interface {{v0, v9, v10, v3, v2}}, Lcom/android/server/facerecognize/IHnFaceRecognize;->authenticate(JILjava/lang/String;)I
    move-result v0
    if-eqz v0, :marble_started
    invoke-virtual {{v1}}, L{PROVIDER};->clearHonorRequest()V
    :marble_started
    return-void
    :cond_b7
    invoke-virtual {{v1}}, L{PROVIDER};->clearHonorRequest()V
''' + source[end:]
        # 取消时必须同时匹配令牌和完整的请求号，其余沿用原生调度器。
        start = source.index('    iget-wide v0, p0,', source.index(' lambda$cancelAuthentication$13('))
        end = source.index('    :cond_18\n', start)
        source = source[:start] + f'''    iget-object v0, p0, L{PROVIDER};->mHonorToken:Landroid/os/IBinder;
    if-eqz v0, :cond_18
    if-ne v0, p2, :cond_18
    iget-wide v0, p0, L{PROVIDER};->mHonorRequestId:J
    cmp-long v4, v0, p3
    if-nez v4, :cond_18
    iget-wide v0, p0, L{PROVIDER};->mOperationId:J
    iget-object v4, p0, L{PROVIDER};->mIHnFaceRecognize:Lcom/android/server/facerecognize/IHnFaceRecognize;
    if-eqz v4, :cond_18
    iget-object p1, p0, L{PROVIDER};->mHonorPackage:Ljava/lang/String;
    invoke-interface {{v4, v0, v1, p1}}, Lcom/android/server/facerecognize/IHnFaceRecognize;->cancelAuthenticate(JLjava/lang/String;)I
    invoke-virtual {{p0}}, L{PROVIDER};->clearHonorRequest()V
    return-void
''' + source[end:]
        return source + f'''
.method final clearHonorRequest()V
    .registers 3
    const/4 v0, 0x0
    iput-object v0, p0, L{PROVIDER};->mHonorToken:Landroid/os/IBinder;
    iput-object v0, p0, L{PROVIDER};->mHonorPackage:Ljava/lang/String;
    const-wide/16 v0, 0x0
    iput-wide v0, p0, L{PROVIDER};->mHonorRequestId:J
    const-wide/high16 v0, -0x8000000000000000L
    iput-wide v0, p0, L{PROVIDER};->mOperationId:J
    return-void
.end method
'''
    # 先调用原服务。仅在设置的设备名校验收到网络错误时采用本地受限字符集。
    start = source.index('.method public whitelist call(Ljava/lang/String;Ljava/lang/String;Landroid/os/Bundle;)')
    end = source.index('.end method', start)
    body = replace(source[start:end], '.registers 5', '.registers 8')
    body = replace(body, '    return-object v0', r'''    if-eqz v0, :original
    if-nez p3, :original
    const-string/jumbo v1, "textIdentify"
    invoke-virtual {v1, p1}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v1
    if-eqz v1, :original
    iget-object v1, p0, Landroid/content/ContentProviderClient;->mAuthority:Ljava/lang/String;
    const-string v2, "com.hihonor.systemmanager.BlockRulesProvider"
    invoke-virtual {v2, v1}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v1
    if-eqz v1, :original
    invoke-static {}, Landroid/app/ActivityThread;->currentPackageName()Ljava/lang/String;
    move-result-object v1
    const-string v2, "com.android.settings"
    invoke-virtual {v2, v1}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v1
    if-eqz v1, :original
    const-string/jumbo v1, "result"
    invoke-virtual {v0, v1}, Landroid/os/Bundle;->getInt(Ljava/lang/String;)I
    move-result v2
    const/4 v3, 0x2
    if-ne v2, v3, :original
    # 热点名和音频共享使用完全相同的调用参数。只处理直接来自设备名称控制器的请求。
    new-instance v2, Ljava/lang/Throwable;
    invoke-direct {v2}, Ljava/lang/Throwable;-><init>()V
    invoke-virtual {v2}, Ljava/lang/Throwable;->getStackTrace()[Ljava/lang/StackTraceElement;
    move-result-object v2
    array-length v3, v2
    const/4 p0, 0x1
    if-le v3, p0, :original
    aget-object v2, v2, p0
    invoke-virtual {v2}, Ljava/lang/StackTraceElement;->getClassName()Ljava/lang/String;
    move-result-object v3
    const-string p0, "com.android.settings.deviceinfo.DeviceNameController"
    invoke-virtual {p0, v3}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v3
    if-eqz v3, :original
    invoke-virtual {v2}, Ljava/lang/StackTraceElement;->getMethodName()Ljava/lang/String;
    move-result-object v2
    const-string p0, "getDeviceNameContentCheckResult"
    invoke-virtual {p0, v2}, Ljava/lang/String;->equals(Ljava/lang/Object;)Z
    move-result v2
    if-eqz v2, :original
    if-eqz p2, :original
    invoke-virtual {p2}, Ljava/lang/String;->getBytes()[B
    move-result-object v2
    array-length v2, v2
    const/16 v3, 0x20
    if-gt v2, v3, :original
    const-string v2, "[A-Za-z0-9一-鿿](?:[A-Za-z0-9一-鿿 _-]*[A-Za-z0-9一-鿿])?"
    invoke-virtual {p2, v2}, Ljava/lang/String;->matches(Ljava/lang/String;)Z
    move-result v2
    if-eqz v2, :original
    const/4 v2, 0x0
    invoke-virtual {v0, v1, v2}, Landroid/os/Bundle;->putInt(Ljava/lang/String;I)V
    :original
    return-object v0''')
    return source[:start] + body + source[end:]


def patch(path, jar):
    pin, names = INPUTS[path]
    _check_source(jar, pin, path)

    def rewrite(data):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            before, smali, selected, after = (root / p for p in ('before.dex', 'smali', 'selected.dex', 'after.dex'))
            before.write_bytes(data)
            tool = Path(__file__).parent / 'framework-r62/FrameworkDex.java'
            subprocess.run(['javac', '-cp', JADX, '-d', root, *COMMON, HERE / 'SessionDex.java', tool], check=True)
            java = ['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'SessionDex']
            subprocess.run([*java, 'read', before, smali, *(f'L{name};' for name in names)], check=True)
            for name in names:
                file = smali / (name + '.smali')
                file.write_text(edit(name, file.read_text()))
            if path == FRAMEWORK:
                java[-1] = 'FrameworkDex'
                subprocess.run([*java, 'write', before, selected, smali, after], check=True)
                # dexlib2 会丢失测试接口位及一个值为 7 的标记。按成员签名恢复，不按位置复制。
                result = bytearray(after.read_bytes())
                classes, members = _policies(data)
                current, updated = _policies(bytes(result))
                if classes != current or members.keys() != updated.keys():
                    raise ValueError('核心框架类或成员集合变化')
                for key, (access, policy, _) in members.items():
                    flags, _, offset = updated[key]
                    if access != flags:
                        raise ValueError(f'成员访问标志变化 {key}')
                    result[offset] = policy
                result[12:32] = sha1(result[32:]).digest()
                pack_into('<I', result, 8, adler32(result[12:]))
                after.write_bytes(result)
                subprocess.run([*java, 'verify', before, selected, smali, after], check=True)
            else:
                subprocess.run([*java, 'write', before, selected, smali, after, 'verify'], check=True)
            subprocess.run(['dexdump', '-c', after], capture_output=True, check=True)
            return after.read_bytes()

    return replace_stored_dex(jar, 'classes.dex', rewrite)


def apply(tree):
    for path in INPUTS:
        jar = (tree / path).read_bytes()
        meta = path + '.fsv_meta'
        if metadata(jar) != (tree / meta).read_bytes():
            raise ValueError(f'原校验树不一致 {path}')
        result = patch(path, jar)
        check = metadata(result)
        _check_source(result, TARGETS[path], path)
        _check_source(check, TARGETS[meta], meta)
        (tree / path).write_bytes(result)
        (tree / meta).write_bytes(check)
