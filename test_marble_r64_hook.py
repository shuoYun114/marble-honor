from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory
import unittest
from zipfile import ZipFile
from test_marble_r64_apps import SDK, UI, CORE
from test_marble_r63_hook import _Dex, _dex_from_apk
from marble_image import Image
import marble_r65 as r
import marble_r64 as legacy


class Hook(unittest.TestCase):
    def test_dispatch(self):
        stubs = {
            'android/content/Context': '''public class Context {
                public final android.content.pm.PackageManager pm = new android.content.pm.PackageManager();
                public android.content.pm.PackageManager getPackageManager() { return pm; }
                public ContentResolver getContentResolver() { return null; }
                public String getPackageName() { return "sample"; }
                public android.content.pm.ApplicationInfo getApplicationInfo() { return null; }
            }''',
            'android/content/pm/ApplicationInfo': '''public class ApplicationInfo {
                public boolean enabled; public String publicSourceDir; public String[] splitPublicSourceDirs;
            }''',
            'android/content/pm/PackageManager': '''public class PackageManager {
                public ApplicationInfo app;
                public static class NameNotFoundException extends Exception {}
                public ApplicationInfo getApplicationInfo(String id, int flags) throws NameNotFoundException {
                    if (app == null) throw new NameNotFoundException();
                    return app;
                }
            }''',
            'android/provider/Settings': '''public class Settings {
                public static class Global {
                    public static final java.util.Map<String,Integer> data = new java.util.HashMap<>();
                    public static int getInt(android.content.ContentResolver resolver, String key, int fallback) {
                        return data.getOrDefault(key, fallback);
                    }
                }
            }''',
            'android/util/Log': '''public class Log {
                public static int i(String t, String msg) { return 0; }
                public static int w(String t, String msg) { return 0; }
                public static int e(String t, String msg, Throwable error) { throw new AssertionError(msg, error); }
            }''',
            'dalvik/system/PathClassLoader': '''public class PathClassLoader extends ClassLoader {
                public PathClassLoader(String path, ClassLoader parent) { super(parent); }
            }''',
        }
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            for name, source in stubs.items():
                path = root/(name+'.java')
                path.parent.mkdir(parents=True,exist_ok=True)
                path.write_text('package '+name.rsplit('/',1)[0].replace('/','.')+';\n'+source)
            subprocess.run(['javac','--release','11','-cp',SDK,'-sourcepath',CORE,'-d',tmp,
                    *root.rglob('*.java'),legacy.ASSETS/'MarbleHookRuntime.java',UI/'marblehook/Scope.java',
                    legacy.ASSETS/'RuntimeReplay.java'],check=True)
            (root/'approved').write_bytes(b'a'*16536)
            (root/'installed').write_bytes(b'a'*16535+b'b')
            subprocess.run(['java','-ea','-cp',tmp+':'+SDK,'test.RuntimeReplay',root/'approved',root/'installed'],check=True)

    def test_scan(self):
        with TemporaryDirectory() as tmp:
            root=Path(tmp)
            with ZipFile(root/'split.apk','w') as archive:
                archive.writestr('META-INF/xposed/native_init.list','library')
                archive.writestr('META-INF/xposed/scope.list','# comment\norg.example.one\norg.example.two # ok\n*\norg.example.one')
            with ZipFile(root/'plain.apk','w') as archive:
                archive.writestr('assets/other','info')
            sample = root/'Scan.java'
            sample.write_text('''package cn.syhx.marblehook.settings;
            import java.util.*;
            public class Scan {
              public static void main(String[] args) throws Exception {
                ModuleArchive module = new ModuleArchive(); module.read(args[0]);
                assert !module.legacy && !module.modern && module.scopes.isEmpty();
                module.read(args[1]); assert module.modern;
                assert module.scopes.equals(Set.of("org.example.one", "org.example.two"));
                ModuleArchive old = new ModuleArchive(); old.read(args[2]);
                old.addScope("com.android.systemui"); assert old.legacy && !old.modern;
                assert !old.entries.isEmpty() && old.scopes.equals(Set.of("com.android.systemui"));
              }
            }''')
            subprocess.run(['javac','--release','11','-d',tmp,sample,UI/'marblehook/settings/ModuleArchive.java'],check=True)
            subprocess.run(['java','-ea','-cp',tmp,'cn.syhx.marblehook.settings.Scan',root/'plain.apk',root/'split.apk',
                            r.ROOT/'marble-panel-r63/lockpanel.apk'],check=True)

    def test_lsposed_gate(self):
        text=(r.ROOT/'marble-hook-r63/native/marblehook.cpp').read_text()
        gate=text[text.index('    // Only yield to an enabled framework'):text.index('    read_system_scopes();')]
        with TemporaryDirectory() as tmp:
            source=Path(tmp)/'gate.cpp'
            source.write_text('''#include <set>
#include <string>
#include <cassert>
#define LOGI(...) ((void)0)
#define F_OK 0
std::set<std::string> files;
int access(const char* key,int) {return files.count(key)?0:-1;}
bool active;
void start() {active=false;
'''+gate+'''
active=true;}
int main(){
    files={"org.lsposed.manager"}; start(); assert(active);
    for(auto id:{"zygisk_lsposed","riru_lsposed","zygisk_lsposed_mod"}) {
        auto prefix=std::string("/data/adb/modules/")+id+"/";
        files={prefix+"module.prop"}; start(); assert(!active);
        files.insert(prefix+"disable"); start(); assert(active);
        files={prefix+"module.prop",prefix+"remove"}; start(); assert(active);
    }
}''')
            subprocess.run(['g++','-std=c++17',source,'-o',Path(tmp)/'gate'],check=True)
            subprocess.run([Path(tmp)/'gate'],check=True)

    def test_artifacts(self):
        core=_Dex((legacy.ASSETS/'out/marblehook-core.dex').read_bytes())
        settings,=_dex_from_apk(legacy.ASSETS/'out/MarbleHookSettings.apk')
        for artifact in (core,settings):
            self.assertIn('Lcn/syhx/marblehook/Scope;',artifact.strings)
            self.assertIn('sameApk',artifact.strings)
            self.assertNotIn('com.chaosz.lockpanel',artifact.strings)
            self.assertNotIn('lockpanel.json',artifact.strings)
        self.assertIn('org.lsposed.manager',settings.strings)
        self.assertIn('/system/framework/marblehook/',core.strings)
        self.assertEqual([n for n in core.strings if '/data/app/' in n],[])
        released = Image(r.OUT / r.NAME)
        for path in ('system/framework/marblehook/marblehook-builtin.apk',
                     'system/priv-app/MarbleHookSettings/MarbleHookSettings.apk'):
            with TemporaryDirectory() as tmp:
                apk = Path(tmp) / Path(path).name
                apk.write_bytes(released.dump(path))
                manifest=subprocess.check_output(['aapt2','dump','badging',apk],text=True)
                self.assertIn("versionCode='65' versionName='r65'",manifest)
