"""r63 wallet overlay. Paths are relative to the root of each EROFS image."""
from dataclasses import replace
from hashlib import sha256
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

SERVICES_TARGETS = {
    'system/framework/services.jar': 'ad70bfaa459d45dbafacaeb363579efe7c23f8096512467a5c3f47112c6eefa3',
    'system/framework/services.jar.fsv_meta': '443547fb9ad7f7356776ff2b675a6bfc8edeb782754522787142b9a1e1b913f6',
}
ROOT = Path(__file__).resolve().parent / 'marble-wallet-r63'
SOURCE = Path('/mnt/d/system/MiCardCompatFresh')
MODULE = SOURCE / 'module/syhx_wallet_restore'
XIAOMI = 'c9009d01ebf9f5d0302bc71b2fe9aa9a47a432bba17308a3111b75d7b2149025'
TSM = 'system/priv-app/SyhxMiuiTSM/MITSMClient.apk'
HOOK = 'system/framework/marblehook/wallet-compat.apk'
CONFIG = 'system/etc/marblehook/modules.d/wallet-compat.json'
PRIV = 'system/etc/permissions/privapp-permissions-syhx-tsm.xml'
LIBS = 'etc/permissions/miui-libraries.xml'
# Also pin the two original build inputs which do not ship as standalone files.
BUILD_INPUTS = {
    'extracted/system_ext_a/framework/miui-framework.jar': 'd137241933ba43c1bca7a57d14f04b4b93e2720da907898e016b23b0adb4b4ec',
    'hook/tsm-shared-uid-compat/app/libs/xposed-api-82.jar': 'f48c635f1c7469fdec0e00ad2ea0b7a6b2f5b55065784a35b7ca3a84615e8e25',
}
DEX = {
    'classes2.dex': '29d88bf8f4114bc31ce7160ad7e4dd1d7fcda76836976e8a1b32af50e8e0d810',
    'classes3.dex': '1325b81e63686185e3f1c99cb5df2e350e64ff9d76fe15b5dff7dc89a3696a0a',
}
FILES = {
    'system': {
        'system/app/MiPayWallet/MiPayWallet.apk': (MODULE / 'payload/MiPayWallet.apk', '4f5b8ecfb544fc6e1927c3a14692770929ece978c69f4b209a2a0307ff47ca08'),
        'system/app/MIUIXiaomiAccount/MIUIXiaomiAccount.apk': (MODULE / 'payload/MIUIXiaomiAccount.apk', 'aa8e16d710097e7e513433c7ba37191d09e454b5fe26d6a3721d3c906343609e'),
        'system/app/MINextpay/MINextpay.apk': (MODULE / 'payload/MINextpay.apk', 'a32703114cee0fb25cca347539323d030e260fcf22ac4ea8fa972b37c295f124'),
        TSM: (MODULE / 'payload/tsm-system/priv-app/SyhxMiuiTSM/MITSMClient.apk', 'b54d9c4594a9b586fccbda23d88084f59e5f06e61d44946b604087991c8bb7f2'),
        PRIV: (ROOT / Path(PRIV).name, '40208c90816b13f8634360e3e8aac42604c29e1884d1a1957564386022b10c9d'),
        CONFIG: (ROOT / 'wallet-compat.json', '4a6f5f3107461793f400f128dd536a378f3731aa27f3733a36cef60eee9224a8'),
        HOOK: (ROOT / 'wallet-compat.apk', '1b6aeee26022c0921ad17eef5f691afaabfaa4986a1bed651275e3fc4fc43deb'),
    },
    'system_ext': {
        'app/miuisystem/miuisystem.apk': (MODULE / 'system/system_ext/app/miuisystem/miuisystem.apk', 'd1097f6834b1184fb9e1a96f7c14e40e59af6fd1a593b28e3349979e2723716e'),
        'priv-app/RtMiCloudSDK/RtMiCloudSDK.apk': (MODULE / 'system/system_ext/priv-app/RtMiCloudSDK/RtMiCloudSDK.apk', 'e45a698ec842bdc27bc62041141638d15ad20b599d17c43001fcc16b7d9336fd'),
        LIBS: (ROOT / Path(LIBS).name, 'f24eec8043bac923b3450e516698143218d436d11b0475c8cd0c758b6362b84b'),
    },
}
# Both partitions already label these directories system_file. No domain or service added.
CIL = ''


def payload(part):
    files = {}
    for path, (source, expected) in FILES[part].items():
        data = source.read_bytes()
        if sha256(data).hexdigest() != expected:
            raise ValueError(f'SHA-256 mismatch: {source}')
        files[path] = data
        if path == HOOK:
            # PackageManager does not register ConsentActivity from framework/.
            files['system/app/WalletCompat/WalletCompat.apk'] = data
        elif source.name in ('MiPayWallet.apk', 'MINextpay.apk', 'MITSMClient.apk'):
            # Bundled apps with extractNativeLibs=true need pre-extracted arm64 libraries.
            # The outer SHA-256 pins the complete archive, including every member.
            with ZipFile(BytesIO(data)) as apk:
                for member in apk.namelist():
                    if member.startswith('lib/arm64-v8a/') and member.endswith('.so'):
                        target = Path(path).parent / 'lib/arm64' / Path(member).name
                        files[str(target)] = apk.read(member)
    return files


def plan():
    result = {}
    for part in ('system', 'system_ext', 'vendor', 'odm'):
        files = payload(part) if part in FILES else {}
        result[part] = {
            'bytes': sum(map(len, files.values())),
            'files': {path: {'sha256': sha256(data).hexdigest(), 'bytes': len(data)}
                      for path, data in sorted(files.items())},
        }
    return result


def _apply(part, tree, nodes):
    tree = Path(tree)
    files = payload(part)
    for path in files:
        if path in nodes or (tree / path).exists():
            raise FileExistsError(path)
        for parent in Path(path).parents:
            if (tree / parent).is_symlink():
                raise ValueError(f'Symlink in destination: {parent}')
    for path, data in files.items():
        for parent in reversed(Path(path).parents):
            if str(parent) not in nodes:
                (tree / parent).mkdir()
                nodes[str(parent)] = nodes[str(parent.parent)][0], 0
        parent_node = nodes[str(Path(path).parent)][0]
        with (tree / path).open('xb') as out:
            out.write(data)
        nodes[path] = replace(parent_node, mode=0o100644), len(data)
    return sorted(files)


def apply_system(tree, nodes):
    return _apply('system', tree, nodes)


def apply_system_ext(tree, nodes):
    return _apply('system_ext', tree, nodes)


def patch_scan(data):
    """在原厂并行扫描入口先隔离固定 TSM，不依赖 system_server 运行时注入。"""
    import subprocess
    from tempfile import TemporaryDirectory
    from marble_face_session_r61 import COMMON, HERE, JADX
    from stage_r45_system import _check_source

    _check_source(data, '0afda303f51461d615dd97a2fbcf4f1eb7171c4960906e3a60389d835c34f9e0', 'services/classes3.dex')
    owner = 'com/android/server/pm/InstallPackageHelper'
    with TemporaryDirectory() as tmp:
        root = Path(tmp)
        before, smali, selected, after = (root / p for p in ('before.dex', 'smali', 'selected.dex', 'after.dex'))
        before.write_bytes(data)
        subprocess.run(['javac', '-cp', JADX, '-d', root, *COMMON, HERE / 'SessionDex.java', ROOT / 'VerifyScan.java'], check=True)
        java = ['java', '-Xmx1g', '-cp', f'{JADX}:{root}', 'SessionDex']
        subprocess.run([*java, 'read', before, smali, f'L{owner};'], check=True)
        file = smali / (owner + '.smali')
        source = file.read_text()
        start = source.index('.method private addForInitLIInner(Lcom/android/internal/pm/parsing/pkg/ParsedPackage;')
        pos = source.index('    #@0\n', start, source.index('.end method', start))
        call = (f'    invoke-static/range {{p1 .. p1}}, L{owner};->isolateMarbleTsm('
                'Lcom/android/internal/pm/parsing/pkg/ParsedPackage;)V\n')
        method = (ROOT / 'isolate.smali').read_text().replace('@PATH@', '/' + TSM).replace(
            '@SHA256@', FILES['system'][TSM][1])
        file.write_text(source[:pos] + call + source[pos:] + '\n' + method)
        subprocess.run([*java, 'write', before, selected, smali, after, 'writeOnly'], check=True)
        subprocess.run([*java[:-1], 'VerifyScan', before, selected, after], check=True)
        subprocess.run(['dexdump', '-c', after], capture_output=True, check=True)
        return after.read_bytes()
