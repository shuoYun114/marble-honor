package cn.syhx.tsmcompat;

import android.accounts.Account;
import android.accounts.AccountManager;
import android.app.Application;
import android.content.pm.PackageManager;
import de.robv.android.xposed.XC_MethodHook;
import de.robv.android.xposed.XposedBridge;
import de.robv.android.xposed.XposedHelpers;

/** Use the authenticator's public API and preserve explicit visibility choices. */
final class AccountVisibilityCompat {
    static void install() {
        XposedHelpers.findAndHookMethod(Application.class, "onCreate", new XC_MethodHook() {
            @Override protected void afterHookedMethod(MethodHookParam call) {
                Application app = (Application) call.thisObject;
                String tsm = "com.miui.tsmclient";
                if (!"com.xiaomi.account".equals(Application.getProcessName())
                        || app.getPackageManager().checkSignatures(app.getPackageName(), tsm)
                        != PackageManager.SIGNATURE_MATCH) return;
                AccountManager manager = AccountManager.get(app);
                manager.addOnAccountsUpdatedListener(accounts -> {
                    for (Account account : accounts) {
                        if (!"com.xiaomi".equals(account.type)) continue;
                        int visibility = manager.getAccountVisibility(account, tsm);
                        if (visibility == AccountManager.VISIBILITY_UNDEFINED) {
                            boolean updated = manager.setAccountVisibility(account, tsm,
                                    AccountManager.VISIBILITY_VISIBLE);
                            XposedBridge.log("[SYHX-Account] visibility updated=" + updated);
                        }
                    }
                }, null, true, new String[] {"com.xiaomi"});
            }
        });
    }
}
