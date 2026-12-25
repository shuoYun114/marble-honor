package cn.syhx.tsmcompat;

import android.app.AndroidAppHelper;
import android.app.Application;
import android.nfc.NfcAdapter;
import android.content.Intent;
import android.content.pm.PackageManager;
import android.util.Log;
import android.nfc.cardemulation.CardEmulation;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedHelpers;

final class NfcRouteCompat {
    static void install(ClassLoader loader) {
        XposedHelpers.findAndHookMethod("i7.d", loader, "l", new XC_MethodHook() {
            @Override protected void afterHookedMethod(MethodHookParam call) {
                if (call.hasThrowable() || !Integer.valueOf(-1).equals(call.getResult())) return;
                Application app = AndroidAppHelper.currentApplication();
                if (app == null) return;
                NfcAdapter adapter;
                try {
                    adapter = NfcAdapter.getDefaultAdapter(app);
                } catch (RuntimeException unavailable) {
                    Log.i("SYHX-NfcRoute", "[SYHX-NfcRoute] eSE route resolved=" + call.getResult()
                            + " preferred=unavailable ese=unknown omapi=unknown service=unknown source=nfc-adapter-failure");
                    return;
                }
                if (adapter == null) return;
                PackageManager pm = app.getPackageManager();
                boolean ese = pm.hasSystemFeature("android.hardware.nfc.ese");
                boolean omapi = pm.hasSystemFeature("android.hardware.se.omapi.ese");
                String preferred = null;
                try {
                    preferred = CardEmulation.getInstance(adapter)
                            .getRouteDestinationForPreferredPaymentService();
                } catch (RuntimeException ignored) {
                    // A missing/hidden preferred payment route is an ordinary absent state.
                }
                boolean service = false;
                try {
                    service = pm.resolveService(new Intent("android.se.omapi.ISecureElementService")
                            .setPackage("com.android.se"), 0) != null;
                } catch (RuntimeException ignored) {
                    // Service resolution can be hidden or unavailable during early process setup.
                }
                boolean explicitPreferred = "eSE".equals(preferred) || "eSE1".equals(preferred);
                boolean fallback = ese && (omapi || service);
                if (explicitPreferred || fallback) {
                    call.setResult(1);
                }
                Log.i("SYHX-NfcRoute", "[SYHX-NfcRoute] eSE route resolved=" + call.getResult()
                        + " preferred=" + preferred + " ese=" + ese + " omapi=" + omapi
                        + " service=" + service + " source="
                        + (explicitPreferred ? "preferred" : fallback ? "capability-fallback" : "none"));
            }
        });
    }
}
