"""离线核对 r63 MarbleHook 产物、app_process64 注入、Xposed 桥接符号与钱包叠加。"""
import io
import json
import os
import re
import struct
import subprocess
import tempfile
import unittest
from hashlib import sha256
from pathlib import Path
from xml.etree import ElementTree
from zipfile import ZipFile

import marble_hook_r63 as hook
import marble_wallet_r63 as wallet
from marble_image import Image
from r46_erofs import inventory
from test_marble_r63_wallet import methods as wallet_methods

ROOT = Path(__file__).resolve().parent
SYSTEM_IMAGE = ROOT / "linux-dsu/r59-connect/system.img"
XPOSED = "Lde/robv/android/xposed/"
ANDROID_APP_HELPER = "Landroid/app/AndroidAppHelper;"
BUILTIN_CONFIG = {
    "id": "marble-builtin",
    "enabled": True,
    "dex": "/system/framework/marblehook/marblehook-builtin.apk",
    "entries": ["cn.syhx.marblehook.builtin.BuiltinEntry"],
    "scopes": [
        "android",
        "com.hihonor.lbs",
        "com.hihonor.android.launcher",
        "cn.syhx.marblehook.settings",
        "com.hihonor.systemserver",
        "com.hihonor.android.chr",
    ],
}
BASELINE = {
    "system/app/HnLBSService/HnLBSService.apk": (
        46270413, "f11bd809d581ecb8c552a896e39a6339ff5855dfeb492f2330d59ea6c3069a38"),
    "system/priv-app/PackageInstaller/PackageInstaller.apk": (
        23119414, "5905241d7085b6c1fc1dff539cf8df4019e912a4e320b22c443722cd56d6cb49"),
    "system/bin/app_process64": (
        51776, "f26e11b0f3ecc85aaa575ae73cdee652dc7f5118863d136123fd8dae6c76bc94"),
    "system/framework/framework.jar": (
        55759455, "5aeda255e6f0b0f37e38437cda95f3a1cbcc6c762fed780a6929671707e68efe"),
    "system/framework/services.jar": (
        32860241, "097f8b073b2456066a509c7a843237d8a07147115a03684e7afb803faa64f241"),
    "system/apex/com.android.art.apex": (
        37773312, "4b1e03419ddaa5b0e607ef21f926026025ab219bcffe544fa72f31b2cf454606"),
}
OBJECT_METHODS = {
    ("clone", "()Ljava/lang/Object;"),
    ("equals", "(Ljava/lang/Object;)Z"),
    ("finalize", "()V"),
    ("getClass", "()Ljava/lang/Class;"),
    ("hashCode", "()I"),
    ("notify", "()V"),
    ("notifyAll", "()V"),
    ("toString", "()Ljava/lang/String;"),
    ("wait", "()V"),
    ("wait", "(J)V"),
    ("wait", "(JI)V"),
}


def _run(*args):
    return subprocess.run(args, capture_output=True, text=True,
                          env=dict(os.environ, LC_ALL="C"))


def _uleb128(data, offset):
    result = 0
    shift = 0
    while True:
        byte = data[offset]
        offset += 1
        result |= (byte & 0x7f) << shift
        if not byte & 0x80:
            return result, offset
        shift += 7


class _Dex:
    """直接解析 DEX 头部表，避免对大型归档做慢速全量文本扫描。"""

    def __init__(self, data):
        if data[:4] != b"dex\n":
            raise ValueError("不是 DEX 文件")
        self.data = data
        (string_ids_size, string_ids_off, type_ids_size, type_ids_off,
         proto_ids_size, proto_ids_off, field_ids_size, field_ids_off,
         method_ids_size, method_ids_off, class_defs_size, class_defs_off) = (
            struct.unpack_from("<12I", data, 56))
        self.strings = []
        for index in range(string_ids_size):
            offset = struct.unpack_from("<I", data, string_ids_off + 4 * index)[0]
            _, offset = _uleb128(data, offset)
            end = data.index(b"\0", offset)
            self.strings.append(data[offset:end].decode("utf-8", "replace"))
        if type_ids_size:
            type_indices = struct.unpack_from(f"<{type_ids_size}I", data, type_ids_off)
            self.types = [self.strings[index] for index in type_indices]
        else:
            self.types = []
        self.protos = [self._proto(index, data, proto_ids_off) for index in range(proto_ids_size)]
        self.fields = []
        for index in range(field_ids_size):
            class_idx, type_idx, name_idx = struct.unpack_from(
                "<HHI", data, field_ids_off + 8 * index)
            self.fields.append((self.types[class_idx], self.strings[name_idx],
                                self.types[type_idx]))
        self.methods = []
        for index in range(method_ids_size):
            class_idx, proto_idx, name_idx = struct.unpack_from(
                "<HHI", data, method_ids_off + 8 * index)
            self.methods.append((self.types[class_idx], self.strings[name_idx],
                                 self.protos[proto_idx]))
        self._class_defs = (class_defs_size, class_defs_off)

    def _proto(self, index, data, proto_ids_off):
        _, return_type, parameters_off = struct.unpack_from(
            "<III", data, proto_ids_off + 12 * index)
        params = []
        if parameters_off:
            count = struct.unpack_from("<I", data, parameters_off)[0]
            if count:
                params = [self.types[type_idx] for type_idx in struct.unpack_from(
                    f"<{count}H", data, parameters_off + 4)]
        return "(" + "".join(params) + ")" + self.types[return_type]

    def classes(self):
        size, offset = self._class_defs
        result = {}
        for index in range(size):
            (class_idx, _, super_idx, interfaces_off, _, _,
             class_data_off, _) = struct.unpack_from("<8I", self.data, offset + 32 * index)
            class_name = self.types[class_idx]
            superclass = self.types[super_idx] if super_idx != 0xffffffff else None
            interfaces = []
            if interfaces_off:
                count = struct.unpack_from("<I", self.data, interfaces_off)[0]
                if count:
                    interfaces = [self.types[type_idx] for type_idx in struct.unpack_from(
                        f"<{count}H", self.data, interfaces_off + 4)]
            fields = set()
            methods = set()
            if class_data_off:
                cursor = class_data_off
                static_fields, cursor = _uleb128(self.data, cursor)
                instance_fields, cursor = _uleb128(self.data, cursor)
                direct_methods, cursor = _uleb128(self.data, cursor)
                virtual_methods, cursor = _uleb128(self.data, cursor)
                for count in (static_fields, instance_fields):
                    field_idx = 0
                    for _ in range(count):
                        diff, cursor = _uleb128(self.data, cursor)
                        _, cursor = _uleb128(self.data, cursor)
                        field_idx += diff
                        fields.add(self.fields[field_idx])
                for count in (direct_methods, virtual_methods):
                    method_idx = 0
                    for _ in range(count):
                        diff, cursor = _uleb128(self.data, cursor)
                        _, cursor = _uleb128(self.data, cursor)
                        _, cursor = _uleb128(self.data, cursor)
                        method_idx += diff
                        methods.add(self.methods[method_idx])
            result[class_name] = {
                "super": superclass,
                "interfaces": interfaces,
                "fields": {(field_name, field_type)
                           for _, field_name, field_type in fields},
                "methods": {(method_name, desc)
                            for _, method_name, desc in methods},
                "declared_fields": fields,
                "declared_methods": methods,
            }
        return result


def _dex_from_apk(path, members=None):
    with ZipFile(path) as archive:
        names = (sorted(name for name in archive.namelist() if name.endswith(".dex"))
                 if members is None else members)
        return [_Dex(archive.read(name)) for name in names]


def _resolve(classes, owner, symbol, kind):
    if owner not in classes:
        return False
    seen = set()
    pending = [owner]
    while pending:
        current = pending.pop()
        if current in seen:
            continue
        seen.add(current)
        info = classes.get(current)
        if info is None:
            continue
        if symbol in info[kind]:
            return True
        if info["super"]:
            pending.append(info["super"])
        pending.extend(info["interfaces"])
    return kind == "methods" and symbol in OBJECT_METHODS


class MarbleHookTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.image = Image(SYSTEM_IMAGE)
        cls.nodes = inventory(SYSTEM_IMAGE)
        temp = tempfile.TemporaryDirectory(dir=ROOT / "marble-hook-r63")
        cls.addClassCleanup(temp.cleanup)
        cls.tmp = Path(temp.name)

    def extract_baseline(self, path):
        target = self.tmp / Path(path).name
        if not target.exists():
            target.write_bytes(self.image.dump(path))
        return target

    def test_original_files(self):
        for path, expected in BASELINE.items():
            with self.subTest(path=path):
                data = self.image.dump(path)
                self.assertEqual((len(data), sha256(data).hexdigest()), expected)
                original = self.tmp / Path(path).name
                original.write_bytes(data)
                if path.endswith("/app_process64"):
                    self.assertEqual(data[:6], b"\x7fELF\x02\x01")
                    self.assertEqual(int.from_bytes(data[18:20], "little"), 183)
                    subprocess.run(["readelf", "-lW", original], check=True,
                                   stdout=subprocess.DEVNULL)
                    continue
                with ZipFile(io.BytesIO(data)) as archive:
                    self.assertIsNone(archive.testzip())
                    if path.endswith(".apex"):
                        self.assertGreater(archive.getinfo("apex_payload.img").file_size, 0)
                        continue
                    self.assertIn("classes.dex", archive.namelist())
                subprocess.run(["dexdump", "-c", original], check=True,
                               stdout=subprocess.DEVNULL)
                if path.endswith(".apk"):
                    subprocess.run(["apksigner", "verify", original], check=True,
                                   stdout=subprocess.DEVNULL)

    def test_patch_app_process64(self):
        source = self.image.dump(hook.APP_PROCESS64)
        self.assertEqual(sha256(source).hexdigest(), hook.APP_PROCESS64_SOURCE)
        original = self.tmp / "app_process64.orig"
        original.write_bytes(source)
        before = _run("readelf", "-d", original)
        self.assertEqual(before.returncode, 0, before.stderr)
        original_needed = re.findall(r"\(NEEDED\).*?\[([^\]]+)\]", before.stdout)
        self.assertEqual(len(original_needed), 14)
        self.assertIn("libandroid_runtime.so", original_needed)

        patched = hook.patch_app_process64(source)
        self.assertEqual(len(patched), 51776)
        self.assertEqual(len(patched), hook.APP_PROCESS64_BYTES)
        self.assertEqual(sha256(patched).hexdigest(), hook.APP_PROCESS64_TARGET)
        target = self.tmp / "app_process64.patched"
        target.write_bytes(patched)

        dynamic = _run("readelf", "-d", target)
        program = _run("readelf", "-lW", target)
        sections = _run("readelf", "-S", target)
        for name, result in (("readelf -d", dynamic), ("readelf -lW", program),
                             ("readelf -S", sections)):
            self.assertEqual(result.returncode, 0, f"{name}: {result.stderr}")

        needed = re.findall(r"\(NEEDED\).*?\[([^\]]+)\]", dynamic.stdout)
        self.assertEqual(needed, [*original_needed, "libmarblehook.so"])
        for library in original_needed:
            self.assertIn(library, needed)
        self.assertGreater(needed.index("libmarblehook.so"),
                           needed.index("libandroid_runtime.so"))

        original_memtag = [line for line in before.stdout.splitlines()
                           if "AARCH64_MEMTAG_MODE" in line]
        patched_memtag = [line for line in dynamic.stdout.splitlines()
                          if "AARCH64_MEMTAG_MODE" in line]
        self.assertTrue(original_memtag)
        self.assertEqual(patched_memtag, original_memtag)

        rows = {}
        for line in program.stdout.splitlines():
            parts = line.split()
            if parts and parts[0] in ("LOAD", "DYNAMIC", "GNU_RELRO"):
                rows.setdefault(parts[0], []).append(parts)
        loads = rows.get("LOAD", [])
        self.assertTrue(loads)
        for row in loads:
            self.assertEqual(int(row[-1], 16), 0x4000, row)
        dynamics = rows.get("DYNAMIC", [])
        self.assertEqual(len(dynamics), 1)
        self.assertEqual(int(dynamics[0][1], 16), 0x84c0)
        self.assertEqual(int(dynamics[0][4], 16), 0x280)
        relros = rows.get("GNU_RELRO", [])
        self.assertEqual(len(relros), 1)
        self.assertEqual(int(relros[0][4], 16), 0x740)
        self.assertEqual(int(relros[0][5], 16), 0x1000)
        self.assertIn(".dynamic", sections.stdout)
        self.assertIn(".dynstr", sections.stdout)

    def test_artifacts_and_dependencies(self):
        self.assertEqual(len(hook.FILES), 7)
        for path, (source, expected) in hook.FILES.items():
            with self.subTest(path=path):
                self.assertEqual(sha256(source.read_bytes()).hexdigest(), expected)
        config_path, config_sha256 = hook.FILES[
            "system/etc/marblehook/modules.d/00-marble-builtin.json"]
        self.assertEqual(config_path, ROOT / "marble-hook-r63/00-marble-builtin.json")
        config_data = config_path.read_bytes()
        self.assertEqual(sha256(config_data).hexdigest(), config_sha256)
        self.assertEqual(json.loads(config_data), BUILTIN_CONFIG)

        for name in ("libmarblehook.so", "liblsplant.so"):
            with self.subTest(library=name):
                path, _ = hook.FILES[f"system/lib64/{name}"]
                result = _run("readelf", "-d", path)
                self.assertEqual(result.returncode, 0, result.stderr)
                needed = re.findall(r"\(NEEDED\).*?\[([^\]]+)\]", result.stdout)
                self.assertTrue(needed)
                self.assertFalse(any("libc++_shared" in dep or "shadowhook" in dep for dep in needed),
                                 (name, needed))
                for dep in needed:
                    if dep == "liblsplant.so":
                        continue
                    self.assertIn(f"system/lib64/{dep}", self.nodes, f"{name}: {dep}")

        core_dex, _ = hook.FILES["system/framework/marblehook/marblehook-core.dex"]
        builtin_apk, _ = hook.FILES[
            "system/framework/marblehook/marblehook-builtin.apk"]
        checks = (
            ("dexdump -c core", ("dexdump", "-c", core_dex)),
            ("dexdump -c builtin", ("dexdump", "-c", builtin_apk)),
            ("apksigner builtin", ("apksigner", "verify", builtin_apk)),
            ("zipalign builtin", ("zipalign", "-c", "4", builtin_apk)),
        )
        for label, command in checks:
            with self.subTest(check=label):
                result = _run(*command)
                self.assertEqual(result.returncode, 0, f"{label}: {result.stderr}")

    def test_xposed_bridge_symbols(self):
        core_path = ROOT / "marble-hook-r63/out/marblehook-core.dex"
        owned = (XPOSED, ANDROID_APP_HELPER)
        data = core_path.read_bytes()
        self.assertIn(b'cn.syhx.marblehook.status', data)
        self.assertIn(b'newApplication', data)
        self.assertNotIn(b'createOrUpdateClassLoaderLocked', data)
        classes = _Dex(data).classes()
        declared_classes = {name for name in classes
                            if any(name.startswith(prefix) for prefix in owned)}
        declared_fields = {field for info in classes.values()
                           for field in info["declared_fields"]
                           if any(field[0].startswith(prefix) for prefix in owned)}
        declared_methods = {method for info in classes.values()
                            for method in info["declared_methods"]
                            if any(method[0].startswith(prefix) for prefix in owned)}
        self.assertTrue(declared_classes)
        self.assertTrue(declared_fields)
        self.assertTrue(declared_methods)
        self.assertEqual(
            classes["Lde/robv/android/xposed/XC_MethodReplacement;"]["super"],
            "Lde/robv/android/xposed/XC_MethodHook;")
        self.assertTrue(_resolve(
            classes, "Lde/robv/android/xposed/XC_MethodReplacement;",
            ("dispatchBefore", "(Lde/robv/android/xposed/XC_MethodHook$MethodHookParam;)V"),
            "methods"))
        self.assertTrue(_resolve(
            classes, "Lde/robv/android/xposed/XC_MethodReplacement;",
            ("toString", "()Ljava/lang/String;"), "methods"))
        self.assertFalse(_resolve(
            classes, "Lde/robv/android/xposed/XC_MethodHook;",
            ("absentMethod", "()V"), "methods"))

        sources = (
            ("wallet-compat.apk", _dex_from_apk(
                ROOT / "marble-wallet-r63/wallet-compat.apk", ["classes.dex"])),
            ("marblehook-builtin.apk", _dex_from_apk(
                ROOT / "marble-hook-r63/out/marblehook-builtin.apk")),
        )
        for label, dexes in sources:
            referenced_types = set()
            referenced_fields = set()
            referenced_methods = set()
            for dex in dexes:
                for descriptor in dex.types:
                    base = descriptor.lstrip("[")
                    if base.startswith(XPOSED) or base == ANDROID_APP_HELPER:
                        referenced_types.add(base)
                for field in dex.fields:
                    if field[0].startswith(XPOSED) or field[0] == ANDROID_APP_HELPER:
                        referenced_fields.add(field)
                for method in dex.methods:
                    if method[0].startswith(XPOSED) or method[0] == ANDROID_APP_HELPER:
                        referenced_methods.add(method)
            with self.subTest(source=label):
                self.assertTrue(referenced_types)
                self.assertTrue(referenced_fields)
                self.assertTrue(referenced_methods)
                for descriptor in sorted(referenced_types):
                    self.assertIn(descriptor, declared_classes, f"{label}: {descriptor}")
                for field in sorted(referenced_fields):
                    self.assertTrue(
                        _resolve(classes, field[0], (field[1], field[2]), "fields"),
                        f"{label}: {field}")
                for method in sorted(referenced_methods):
                    self.assertTrue(
                        _resolve(classes, method[0], (method[1], method[2]), "methods"),
                        f"{label}: {method}")

    def test_zygote_table_and_art(self):
        runtime = self.image.dump("system/lib64/libandroid_runtime.so")
        self.assertEqual(sha256(runtime).hexdigest(),
                         "af1c7d66bf2fc89ac33d4792c6536bd713d967fc7121855bb03e2250a475cf67")
        native = (hook.ROOT / "out/libmarblehook.so").read_bytes()
        for symbol in (b"_ZN7android14AndroidRuntime5startEPKcRKNS_6VectorINS_7String8EEEb",
                       b"_ZN7android14AndroidRuntime7startVmEPP7_JavaVMPP7_JNIEnvbb"):
            self.assertIn(symbol + b"\0", runtime)
            self.assertIn(symbol + b"\0", native)
        rc = self.image.dump("system/etc/init/hw/init.zygote64.rc")
        self.assertIn(b"--zygote", rc.splitlines()[0].split())
        owner = "Lcom/android/internal/os/Zygote;"
        declared = wallet_methods(self.extract_baseline("system/framework/framework.jar"), [owner])
        # PT_LOAD file offsets equal virtual addresses in this pinned runtime.
        for slot, name in ((0x3655c0, "nativeForkAndSpecialize"), (0x3655d8, "nativeForkSystemServer"),
                           (0x365668, "nativeSpecializeAppProcess")):
            n, s, code = struct.unpack_from("<3Q", runtime, slot)
            self.assertEqual(runtime[n:runtime.index(b"\0", n)].decode(), name)
            self.assertTrue(0x158000 <= code < 0x347810)
            sig = runtime[s:runtime.index(b"\0", s)]
            self.assertIn((owner, name, sig.decode()), declared)
            self.assertIn(sig + b"\0", native)
        with ZipFile(self.extract_baseline("system/apex/com.android.art.apex")) as apex:
            art_img = self.tmp / "art.img"
            art_img.write_bytes(apex.read("apex_payload.img"))
        art = self.tmp / "libart.so"
        art.write_bytes(Image(art_img).dump("lib64/libart.so"))
        self.assertEqual(sha256(art.read_bytes()).hexdigest(),
                         "dfe48b28dae8daafe118fa548023b44cdac02dae8b54828376971a69ea906eb8")
        symbols = {line.split()[-1] for line in subprocess.check_output(
            ["nm", "--defined-only", art], text=True).splitlines() if line.strip()}
        self.assertIn("_ZN3art3JNIILb0EE15RegisterNativesEP7_JNIEnvP7_jclassPK15JNINativeMethodi", symbols)
        plant = (hook.ROOT / "out/liblsplant.so").read_bytes()
        requests = set(re.findall(rb"(?:_ZNK?3art|art_quick_|artInterpreter)[a-zA-Z0-9_]+", plant))
        snapshot = dict(line.split() for line in (hook.ROOT / "art37.txt").read_text().splitlines())
        self.assertEqual({key.decode() for key in requests}, snapshot.keys())
        dynamic = {line.split()[-1] for line in subprocess.check_output(
            ["nm", "-D", "--defined-only", art], text=True).splitlines() if line.strip()}
        exact = {re.split(r"[.$]", s)[0] for s in symbols}
        for key, status in snapshot.items():
            actual = ("dynsym" if key in dynamic else "symtab" if key in symbols else
                      "suffix" if key in exact else "missing")
            if status == "missing":
                self.assertFalse(any(s.startswith(key) for s in symbols), key)
            self.assertEqual(actual, status, key)
        old = "_ZN3art3jit12JitCodeCache19GarbageCollectCacheEPNS_6ThreadE"
        new = "_ZN3art3jit12JitCodeCache12DoCollectionEPNS_6ThreadE"
        self.assertEqual(snapshot[old], "missing")
        self.assertIn(new, symbols)
        self.assertIn(new, dynamic)
        # 6.4 resolves the JIT GC hook at 0x65b8. A null address falls through to
        # "Failed to init jit code cache", then stores false in the Init result.
        self.assertEqual(plant[0x3042:0x3042 + len(old)], old.encode())
        self.assertEqual(plant[0x65b8:0x65c8], bytes.fromhex("4154fe50 62078052 ea440094 600100b5"))
        self.assertEqual(plant[0x65ec:0x65f0], bytes.fromhex("3cfcff17"))
        self.assertEqual(plant[0x56e4:0x56e8], bytes.fromhex("e8031f2a"))
        for symbol in (old, new):
            self.assertIn(symbol.encode() + b"\0", native)

    def test_builtin_target_signatures(self):
        targets = {
            "system/framework/services.jar": [
                ("Lcom/android/server/display/mode/DisplayModeDirector$AppRequestObserver;",
                 "setAppRequest", "(IIFFF)V"),
                ("Lcom/android/server/pm/PackageManagerServiceUtils;",
                 "isDowngradePermitted", "(IZ)Z"),
                *[("Lcom/android/server/pm/PackageManagerServiceUtils;", "checkDowngrade",
                   "(" + args + "Landroid/content/pm/PackageInfoLite;)V") for args in
                  ("JI[Ljava/lang/String;[I", "Lcom/android/server/pm/PackageSetting;",
                   "Lcom/android/server/pm/pkg/AndroidPackage;")],
                *[("Lcom/android/server/display/" + cls + ";", "notifyThrottling",
                   "(Landroid/os/Temperature;)V") for cls in ("mode/SkinThermalStatusObserver",
                   "brightness/clamper/BrightnessThermalModifier$ThermalStatusObserver")],
            ],
            "system/app/HnLBSService/HnLBSService.apk": [
                ("LL5/a;", "d", "()Z"),
                ("Lcom/hihonor/locatorservice/ability/nlpservice/HnNLPService;",
                 "onBind", "(Landroid/content/Intent;)Landroid/os/IBinder;"),
            ],
            "system/app/HnLauncher6/HnLauncher6.apk": [
                ("Lcom/hihonor/android/launcher/Settings;", "handleLoadPiflows",
                 "(Landroid/content/SharedPreferences;)V"),
            ],
            "system/priv-app/HnSystemServer/HnSystemServer.apk": [
                ("Lcom/hihonor/systemserver/deviceinfo/HwDeviceInfoExServiceEx;",
                 "getHwFactoryInterfaceService", "()V"),
                ("Lcom/hihonor/systemserver/deviceinfo/HwDeviceInfoExServiceEx;",
                 "initAidlService", "()V"),
                ("Lcom/hihonor/systemserver/deviceinfo/HwDeviceInfoExServiceEx;",
                 "initHalService", "()V"),
                ("Lcom/hihonor/systemserver/deviceinfo/HwDeviceInfoExServiceEx;",
                 "getDeviceInfo", "(I)Ljava/lang/String;"),
                ("Lcom/hihonor/systemserver/deviceinfo/HwDeviceInfoExServiceEx;",
                 "setDeviceInfo", "(ILjava/lang/String;)I"),
                ("Lcom/hihonor/systemserver/deviceinfo/HwDeviceInfoExServiceEx$1;",
                 "handleMessage", "(Landroid/os/Message;)V"),
            ],
            "system/app/HnChrService/HnChrService.apk": [
                ("Lcom/hihonor/android/chr/MonitorLogManager;",
                 "uploadToImonitor", "(Lcom/hihonor/android/util/IMonitorEx$EventStreamEx;)Z"),
                ("Lcom/hihonor/android/chr/ProtocolLogManager;",
                 "handleMessage", "(Landroid/os/Message;)V"),
            ],
            "system/framework/framework.jar": [
                ("Lcom/android/internal/os/RuntimeInit;", "findStaticMain",
                 "(Ljava/lang/String;[Ljava/lang/String;Ljava/lang/ClassLoader;)Ljava/lang/Runnable;"),
                ("Landroid/app/ActivityThread;", "currentApplication", "()Landroid/app/Application;"),
                *[("Landroid/os/Temperature;", name, desc) for name, desc in
                  (("<init>", "(FILjava/lang/String;I)V"), ("getStatus", "()I"), ("getValue", "()F"),
                   ("getName", "()Ljava/lang/String;"), ("getType", "()I"))],
                ("Landroid/app/Instrumentation;", "newApplication",
                 "(Ljava/lang/ClassLoader;Ljava/lang/String;Landroid/content/Context;)Landroid/app/Application;"),
                ("Landroid/app/LoadedApk;", "createOrUpdateClassLoaderLocked",
                 "(Ljava/util/List;)V"),
            ],
        }
        for source, required in targets.items():
            with self.subTest(source=source):
                path = self.extract_baseline(source)
                found = wallet_methods(path, [owner for owner, _, _ in required])
                for symbol in required:
                    self.assertIn(symbol, found)

    def test_builtin_global_settings_contract(self):
        source = (ROOT / "marble-hook-r63/builtin/src/cn/syhx/marblehook/builtin/BuiltinEntry.java").read_text()
        defaults = {
            "global_120hz": "true",
            "core_patch_downgrade": "true",
            "core_patch_authcreak": "false",
            "core_patch_digest_creak": "false",
            "disable_flag_secure": "false",
            "disable_thermal": "false",
            "honor_lbs": "true",
        }
        for name, default in defaults.items():
            with self.subTest(setting=name):
                self.assertIn(f'new Flag("{name}", {default})', source)
        self.assertIn('"marble_hook_" + name', source)
        self.assertIn('"persist.marble.hook." + name', source)
        self.assertIn('expires = now + 1000;', source)
        self.assertIn('if (SETTINGS.equals(pkg))', source)
        self.assertIn('"isHookActive"', source)
        self.assertIn('"getActiveSummary"', source)

    def test_scope_cache_and_controls(self):
        native = (hook.ROOT / "native/marblehook.cpp").read_text()
        self.assertEqual(native.count("read_system_scopes();"), 1)
        work = self.tmp / "scope-cache"
        work.mkdir()
        for name in ("00-marble-builtin.json", "wallet-compat.json"):
            (work / name).write_bytes(((hook.ROOT if name.startswith("00") else wallet.ROOT) / name).read_bytes())
        (work / "disabled.json").write_text('{"enabled":false,"scopes":["ignored"]}')
        program = work / "scope.cpp"
        program.write_text("""
#include <dirent.h>
#include <fcntl.h>
#include <sys/stat.h>
#include <unistd.h>
#include <cstring>
#include <string>
#include <string_view>
#include <vector>
#include <cassert>
#define LOGE(...)
const char *kModulesDir = ".";
""" + native[native.index("bool read_file_all("):native.index("// Dobby <->")] + """
int main() {
    read_system_scopes();
    assert(chdir("..") == 0);
    assert(should_activate_for_process("com.miui.tsmclient:daemon"));
    assert(should_activate_for_process("com.hihonor.android.chr"));
    assert(!should_activate_for_process("com.miui.tsmclient.fake"));
    assert(!should_activate_for_process("ignored"));
    assert(!should_activate_for_process(""));
}
""")
        subprocess.run(["c++", "-std=c++17", program, "-o", work / "check"], check=True)
        subprocess.run([work / "check"], cwd=work, check=True)
        with ZipFile(hook.FILES[hook.SETTINGS_APK][0]) as apk:
            settings = apk.read("classes.dex")
        self.assertIn(b"hw_screen_freq", settings)
        self.assertIn(b"marble_scope_", settings)
        self.assertIn(b"marble_scope_", (hook.ROOT / "out/marblehook-core.dex").read_bytes())

    def test_settings_app_contract(self):
        package = "cn.syhx.marblehook.settings"
        permission = "android.permission.WRITE_SECURE_SETTINGS"
        apk, _ = hook.FILES[hook.SETTINGS_APK]
        allowlist, _ = hook.FILES[hook.SETTINGS_PERMISSIONS]
        self.assertEqual(apk, hook.ROOT / "out/MarbleHookSettings.apk")
        self.assertEqual(allowlist, hook.ROOT / "settings-app/privapp-permissions-marblehook.xml")
        for command in (("apksigner", "verify", apk), ("zipalign", "-c", "4", apk)):
            result = _run(*command)
            self.assertEqual(result.returncode, 0, result.stderr)
        badging = _run("aapt2", "dump", "badging", apk)
        self.assertEqual(badging.returncode, 0, badging.stderr)
        for expected in (f"package: name='{package}' versionCode='63' versionName='r63'",
                         "minSdkVersion:'31'", "targetSdkVersion:'35'",
                         f"launchable-activity: name='{package}.MainActivity'"):
            self.assertIn(expected, badging.stdout)
        self.assertEqual(re.findall(r"^uses-permission: name='([^']+)'", badging.stdout, re.M),
                         [permission])
        xml = ElementTree.parse(allowlist).getroot()
        self.assertEqual(xml.tag, "permissions")
        app, = xml
        self.assertEqual((app.tag, app.attrib), ("privapp-permissions", {"package": package}))
        grant, = app
        self.assertEqual((grant.tag, grant.attrib), ("permission", {"name": permission}))

        dex, = _dex_from_apk(apk)
        bridge = package + ".MarbleHookStatusBridge"
        bridge_descriptor = "L" + bridge.replace(".", "/") + ";"
        bridge_methods = dex.classes()[bridge_descriptor]["methods"] - {("<init>", "()V")}
        self.assertEqual(bridge_methods, {("isHookActive", "()Z"),
                                          ("getActiveSummary", "()Ljava/lang/String;")})
        builtin, = _dex_from_apk(hook.ROOT / "out/marblehook-builtin.apk")
        self.assertIn(bridge, builtin.strings)
        builtin_source = (hook.ROOT / "builtin/src/cn/syhx/marblehook/builtin/BuiltinEntry.java").read_text()
        hooks = re.findall(r'findAndHookMethod\(bridge,\s*lpparam\.classLoader,\s*"(\w+)",\s*'
                           r'(?:new XC_MethodHook\(|de\.robv\.android\.xposed\.XC_MethodReplacement\.returnConstant\()',
                           builtin_source)
        self.assertCountEqual(hooks, [name for name, _ in bridge_methods])
        self.assertLessEqual({*hooks}, set(builtin.strings))

        power_source = (wallet.ROOT / "src/cn/syhx/tsmcompat/PowerShortcutCompat.java").read_text()
        power_key, = re.findall(r'String ENABLED = "([^"]+)";', power_source)
        self.assertRegex(power_source, r'Settings\.Global\.getInt\(context\.getContentResolver\(\), ENABLED,')
        prefix, = re.findall(r'key = "([^"]+)" \+ name;', builtin_source)
        flag_names = re.findall(r'new Flag\("([^"]+)", (?:true|false)\)', builtin_source)
        self.assertLessEqual({prefix, *flag_names}, set(builtin.strings))
        compiled_keys = {key for key in dex.strings if key.startswith((prefix, "syhx_tsm_"))}
        self.assertEqual(len(compiled_keys), 8)
        self.assertSetEqual(compiled_keys, {prefix + name for name in flag_names} | {power_key})

    def test_apply_with_wallet_and_selinux(self):
        self.assertEqual(hook.CIL, "")
        wallet_files = sorted(wallet.plan()["system"]["files"])
        hook_files = sorted(hook.FILES)
        self.assertEqual(len(hook_files), 7)
        self.assertTrue(wallet_files)
        root = Path(tempfile.mkdtemp(dir=self.tmp))
        for order, applies in (
            ("hook-first", (hook.apply_system, wallet.apply_system)),
            ("wallet-first", (wallet.apply_system, hook.apply_system)),
        ):
            with self.subTest(order=order):
                nodes = self.nodes.copy()
                tree = root / order
                tree.mkdir()
                for path in (hook.APP_PROCESS64, *hook_files, *wallet_files):
                    for parent in Path(path).parents:
                        if str(parent) in nodes:
                            (tree / parent).mkdir(parents=True, exist_ok=True)
                (tree / hook.APP_PROCESS64).write_bytes(
                    self.image.dump(hook.APP_PROCESS64))
                results = [apply_system(tree, nodes) for apply_system in applies]
                if order == "hook-first":
                    hook_result, wallet_result = results
                else:
                    wallet_result, hook_result = results
                self.assertEqual(hook_result, hook_files)
                self.assertEqual(wallet_result, wallet_files)

                self.assertIn(hook.APP_PROCESS64, nodes)
                self.assertEqual(
                    nodes[hook.APP_PROCESS64][0].attrs.get("security.selinux"),
                    b"u:object_r:zygote_exec:s0")
                patched = (tree / hook.APP_PROCESS64).read_bytes()
                self.assertEqual(
                    (len(patched), sha256(patched).hexdigest()),
                    (hook.APP_PROCESS64_BYTES, hook.APP_PROCESS64_TARGET))
                self.assertEqual(nodes[hook.APP_PROCESS64][1], len(patched))

                for path in hook_files:
                    data = (tree / path).read_bytes()
                    self.assertEqual(sha256(data).hexdigest(),
                                     hook.FILES[path][1], path)
                    self.assertEqual(nodes[path][1], len(data))
                    if path.startswith("system/lib64/") and path.endswith(".so"):
                        self.assertEqual(
                            nodes[path][0].attrs.get("security.selinux"),
                            b"u:object_r:system_lib_file:s0", path)
                    else:
                        self.assertEqual(
                            nodes[path][0].attrs.get("security.selinux"),
                            b"u:object_r:system_file:s0", path)
                for path in (wallet.HOOK, wallet.CONFIG):
                    self.assertEqual(
                        nodes[path][0].attrs.get("security.selinux"),
                        b"u:object_r:system_file:s0", path)
                added = nodes.keys() - self.nodes.keys()
                self.assertEqual(
                    {path for path in added
                     if path.startswith("system/lib64/") and path.endswith(".so")},
                    {path for path in hook_files
                     if path.startswith("system/lib64/") and path.endswith(".so")})
                for path in added:
                    if ("marblehook" in path.lower() and not (
                            path.startswith("system/lib64/") and path.endswith(".so"))):
                        self.assertEqual(
                            nodes[path][0].attrs.get("security.selinux"),
                            b"u:object_r:system_file:s0", path)


if __name__ == "__main__":
    unittest.main()
