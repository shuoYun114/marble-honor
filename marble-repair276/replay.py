"""Exercise the two callback bodies on the host without an Android device."""
from pathlib import Path
import subprocess
import tempfile

root = Path(__file__).resolve().parent
wallet = (root / 'IsolationEntry.java').read_text().split('beforeHookedMethod(MethodHookParam call) {',1)[1].split('                    }\n                    });',1)[0]
editor = (root / 'GalleryCompat.java').read_text().split('afterHookedMethod(MethodHookParam call) {',1)[1].split('                        }\n                    });',1)[0]
code = '''import java.util.*;
class Replay {
    static class Intent {
        final String action;
        int flags;
        Map<String,Object> extras = new HashMap<>();
        Intent(String name) { action = name; }
        Intent setFlags(int value) { flags = value; return this; }
        Intent putExtra(String key,Object value) { extras.put(key,value); return this; }
    }
    static class Context {
        boolean foreground, allowed;
        Intent sent;
        int checkSelfPermission(String name) { return allowed ? 0 : -1; }
        Context getSystemService(Class<?> type) { return this; }
        boolean isUserForeground() { return foreground; }
        void sendBroadcast(Intent intent) { sent = intent; }
    }
    static class XposedHelpers {
        static Object getObjectField(Object receiver, String key) {
            if (key.equals("mContext")) return receiver;
            if (key.equals("mName")) return "eSE1";
            throw new AssertionError(key);
        }
    }
    static class Param {
        Context thisObject = new Context();
        Object[] args = {false};
        boolean handled;
        Throwable error;
        Throwable getThrowable() { return error; }
        void setResult(Object result) { handled = true; error = null; }
    }
    static void state(Param call) {''' + wallet + '''}
    static void resources(Param call) {''' + editor + '''}
    public static void main(String[] args) {
        for (int i=0; i<8; i++) {
            Param p = new Param();
            Context c = p.thisObject;
            c.foreground = (i&1)!=0;
            c.allowed = (i&2)!=0;
            p.args[0] = (i&4)!=0;
            state(p);
            assert p.handled == !c.allowed;
            assert (c.sent!=null) == (c.foreground && !c.allowed);
            if (c.sent!=null) {
                assert c.sent.action.equals("android.se.omapi.action.SECURE_ELEMENT_STATE_CHANGED");
                assert c.sent.flags == 1073741824;
                assert c.sent.extras.equals(Map.of("android.se.omapi.extra.READER_NAME", "eSE1",
                        "android.se.omapi.extra.READER_STATE", p.args[0]));
            }
        }
        String missing = "Method getOrCreateActivityResourcesStructLocked with parameters [interface android.os.IBinder] not found in null";
        Throwable[] errors = {new RuntimeException(new NoSuchMethodException(missing)),
            new RuntimeException(new NoSuchMethodException("other")),new RuntimeException(new SecurityException(missing)),null};
        for (int i=0; i<errors.length; i++) {
            Param p = new Param();
            p.error = errors[i];
            resources(p);
            assert p.handled == (i==0);
            assert p.error == (i==0 ? null : errors[i]);
        }
        System.out.println("8 state notification and 4 editor callback cases passed");
    }
}'''
with tempfile.TemporaryDirectory() as temp:
    source = Path(temp) / 'Replay.java'
    source.write_text(code)
    android = '/mnt/d/dev_tools/android-sdk/platforms/android-35/android.jar'
    subprocess.run(['javac','-cp',android,source],check=True)
    subprocess.run(['java','-ea','-cp',temp+':'+android,'Replay'],check=True)
